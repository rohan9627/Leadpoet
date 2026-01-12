"""
HuggingFace LLM Scorer for Lead Sorcerer Domain Tool.

This module provides HuggingFace Inference API integration to replace OpenRouter.
Uses free tier models like Llama 3.2 or Mistral for scoring.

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


class HuggingFaceScorer:
    """LLM-based domain scoring using HuggingFace Inference API."""

    def __init__(
        self,
        api_key: str,
        semaphore_pool: AsyncSemaphorePool,
        model_name: str = "meta-llama/Llama-3.2-3B-Instruct",
    ):
        """
        Initialize HuggingFace scorer.

        Args:
            api_key: HuggingFace API key (get from https://huggingface.co/settings/tokens)
            semaphore_pool: Semaphore pool for rate limiting
            model_name: HuggingFace model to use (default: Llama 3.2 3B)
        """
        self.api_key = api_key
        self.semaphore_pool = semaphore_pool
        self.model_name = model_name
        self.base_url = f"https://api-inference.huggingface.co/models/{model_name}"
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
        Score a domain using HuggingFace LLM.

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

                payload = {
                    "inputs": prompt,
                    "parameters": {
                        "temperature": 0.0,
                        "max_new_tokens": 500,
                        "return_full_text": False,
                    },
                }

                async with httpx.AsyncClient(timeout=(10.0, 60.0)) as client:
                    response = await client.post(
                        self.base_url, headers=headers, json=payload
                    )
                    response.raise_for_status()
                    result = response.json()

                    # Handle HuggingFace response format
                    if isinstance(result, list) and len(result) > 0:
                        generated_text = result[0].get("generated_text", "")
                    elif isinstance(result, dict):
                        generated_text = result.get("generated_text", "")
                    else:
                        generated_text = str(result)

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
                            f"Failed to parse HuggingFace response: {e}. "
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
                if e.response.status_code == 503:
                    self.logger.warning(
                        "HuggingFace model is loading. This can take 30-60 seconds "
                        "for free tier models. Retrying..."
                    )
                    # Wait and retry once
                    await asyncio.sleep(5)
                    return await self.score_domain(title, snippet, query, icp_text)

                self.logger.error(f"HuggingFace API error: {e}")
                return (
                    0.0,
                    f"API error: {e}",
                    ["api_error"],
                    self.model_name,
                    prompt_fingerprint,
                )

            except Exception as e:
                self.logger.error(f"HuggingFace scoring failed: {e}")
                return (
                    0.0,
                    f"Scoring failed: {str(e)}",
                    ["scoring_error"],
                    self.model_name,
                    prompt_fingerprint,
                )

