"""
Groq LLM Scorer for Lead Sorcerer Domain Tool.

This module provides Groq API integration to replace OpenRouter/HuggingFace.
Groq offers extremely fast inference with free tier support.

Features:
- Ultra-fast inference (~10-20ms per request)
- Free tier: 14,400 requests/day
- OpenAI-compatible API
- No model loading delays
- Works on any droplet size (cloud-based)

Setup:
1. Sign up at https://console.groq.com/
2. Get API key from https://console.groq.com/keys
3. Set GROQ_API_KEY environment variable

Free Tier Limits:
- 14,400 requests/day
- 30 requests/minute
- Perfect for 400 leads/day (only need ~400 scoring requests/day)

Authoritative specifications: BRD §226-280
"""

import asyncio
import hashlib
import json
import logging
import re
from typing import List, Tuple

import httpx

from .common import AsyncSemaphorePool


class GroqScorer:
    """LLM-based domain scoring using Groq API (ultra-fast inference)."""

    def __init__(
        self,
        api_key: str,
        semaphore_pool: AsyncSemaphorePool,
        model_name: str = "llama-3.1-8b-instant",
    ):
        """
        Initialize Groq scorer.

        Args:
            api_key: Groq API key (get from https://console.groq.com/keys)
            semaphore_pool: Semaphore pool for rate limiting
            model_name: Groq model to use (default: llama-3.1-8b-instant)
                       Other options: llama-3.1-70b-versatile, mixtral-8x7b-32768
        """
        self.api_key = api_key
        self.semaphore_pool = semaphore_pool
        self.model_name = model_name
        self.base_url = "https://api.groq.com/openai/v1"
        self.chat_url = f"{self.base_url}/chat/completions"
        self.logger = logging.getLogger(__name__)

    def _build_scoring_prompt(
        self, title: str, snippet: str, query: str, icp_text: str
    ) -> str:
        """
        Build scoring prompt for LLM.

        Args:
            title: SERP result title
            snippet: SERP result snippet
            query: Search query used
            icp_text: ICP description

        Returns:
            Formatted prompt string
        """
        return f"""You are evaluating whether a company matches an Ideal Customer Profile (ICP).

ICP Description: {icp_text}

Search Query: {query}

Company Information:
Title: {title}
Description: {snippet}

Rate this company from 0.0 to 1.0 based on how well it matches the ICP.
Consider factors like:
- Industry relevance
- Company size and stage
- Geographic location
- Technology focus
- Business model alignment

Return only a JSON object with this exact format:
{{
    "score": <float between 0.0 and 1.0>,
    "reason": "<brief explanation of score>",
    "flags": ["<any disqualifying flags like geo_mismatch, size_mismatch, etc.>"]
}}

Example flags: geo_mismatch, size_mismatch, industry_mismatch, stage_mismatch, technology_mismatch"""

    async def score_domain(
        self, title: str, snippet: str, query: str, icp_text: str
    ) -> Tuple[float, str, List[str], str, str]:
        """
        Score a domain using Groq LLM.

        Args:
            title: SERP result title
            snippet: SERP result snippet
            query: Search query used
            icp_text: ICP description

        Returns:
            Tuple of (score, reason, flags, model_used, prompt_fingerprint)
        """
        async with self.semaphore_pool:
            prompt = self._build_scoring_prompt(title, snippet, query, icp_text)
            prompt_fingerprint = hashlib.sha256(prompt.encode()).hexdigest()

            try:
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                }

                # Groq uses OpenAI-compatible chat completions API
                payload = {
                    "model": self.model_name,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a B2B lead qualification specialist. Always return valid JSON only.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.0,  # Deterministic scoring
                    "max_tokens": 500,
                    "response_format": {"type": "json_object"},  # Force JSON response
                }

                async with httpx.AsyncClient(timeout=(5.0, 30.0)) as client:
                    response = await client.post(
                        self.chat_url, headers=headers, json=payload
                    )
                    response.raise_for_status()
                    result = response.json()

                    # Groq returns OpenAI-compatible format
                    if "choices" in result and len(result["choices"]) > 0:
                        message = result["choices"][0].get("message", {})
                        generated_text = message.get("content", "")
                    else:
                        generated_text = str(result)

                    if not generated_text:
                        self.logger.warning("Empty response from Groq")
                        return (
                            0.0,
                            "Empty response from Groq",
                            [],
                            self.model_name,
                            prompt_fingerprint,
                        )

                    # Parse JSON response
                    try:
                        # Extract JSON from response (may include extra text)
                        json_match = re.search(r"\{.*\}", generated_text, re.DOTALL)
                        if json_match:
                            parsed = json.loads(json_match.group(0))
                        else:
                            # Try parsing the whole response
                            parsed = json.loads(generated_text)

                        score = float(parsed.get("score", 0.0))
                        reason = parsed.get("reason", "No reason provided")
                        flags = parsed.get("flags", [])

                        # Validate score range
                        score = max(0.0, min(1.0, score))

                        return score, reason, flags, self.model_name, prompt_fingerprint

                    except (json.JSONDecodeError, ValueError, KeyError) as e:
                        self.logger.warning(
                            f"Failed to parse Groq response: {e}. "
                            f"Response: {generated_text[:200]}"
                        )
                        # Fallback: try to extract score from text
                        score_match = re.search(r'"score":\s*([0-9.]+)', generated_text)
                        if score_match:
                            score = float(score_match.group(1))
                            score = max(0.0, min(1.0, score))
                            return (
                                score,
                                "Parsed from text response",
                                [],
                                self.model_name,
                                prompt_fingerprint,
                            )

                        return (
                            0.0,
                            "Failed to parse response",
                            [],
                            self.model_name,
                            prompt_fingerprint,
                        )

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429:
                    # Rate limit hit
                    retry_after = int(
                        e.response.headers.get("Retry-After", "60")
                    )
                    self.logger.warning(
                        f"Groq rate limit hit. Retry after {retry_after} seconds. "
                        f"Free tier: 30 requests/minute, 14,400 requests/day"
                    )
                    return (
                        0.0,
                        f"Rate limit exceeded - retry after {retry_after}s",
                        ["rate_limit"],
                        self.model_name,
                        prompt_fingerprint,
                    )
                elif e.response.status_code == 401:
                    self.logger.error("Groq API key invalid or missing")
                    return (
                        0.0,
                        "Invalid API key - check GROQ_API_KEY",
                        ["auth_error"],
                        self.model_name,
                        prompt_fingerprint,
                    )

                self.logger.error(f"Groq API error: {e}")
                return (
                    0.0,
                    f"API error: {e}",
                    ["api_error"],
                    self.model_name,
                    prompt_fingerprint,
                )

            except httpx.TimeoutException:
                self.logger.error("Groq request timeout")
                return (
                    0.0,
                    "Request timeout",
                    ["timeout"],
                    self.model_name,
                    prompt_fingerprint,
                )

            except Exception as e:
                self.logger.error(f"Groq scoring failed: {e}")
                return (
                    0.0,
                    f"Scoring failed: {str(e)}",
                    ["scoring_error"],
                    self.model_name,
                    prompt_fingerprint,
                )

