"""
Ollama LLM Scorer for Lead Sorcerer Domain Tool.

This module provides Ollama integration to replace OpenRouter/HuggingFace.
Ollama runs models locally on your machine - completely FREE, no API key needed.

Features:
- Local execution (no API costs)
- No rate limits (runs on your hardware)
- Fast inference after model load
- Supports multiple models (llama3.2:3b, mistral:7b, phi3:mini, etc.)

Setup:
1. Install Ollama: https://ollama.ai/
2. Pull a model: ollama pull llama3.2:3b
3. Start Ollama service (usually runs automatically)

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


class OllamaScorer:
    """LLM-based domain scoring using Ollama (local inference)."""

    def __init__(
        self,
        semaphore_pool: AsyncSemaphorePool,
        model_name: str = "llama3.2:3b",
        base_url: str = "http://localhost:11434",
    ):
        """
        Initialize Ollama scorer.

        Args:
            semaphore_pool: Semaphore pool for rate limiting
            model_name: Ollama model to use (default: llama3.2:3b)
                       Other options: mistral:7b, phi3:mini, llama3.1:8b
            base_url: Ollama API base URL (default: http://localhost:11434)
        """
        self.semaphore_pool = semaphore_pool
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.api_url = f"{self.base_url}/api/generate"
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

    async def _check_ollama_available(self) -> bool:
        """
        Check if Ollama is running and model is available.

        Returns:
            True if Ollama is available, False otherwise
        """
        try:
            async with httpx.AsyncClient(timeout=(2.0, 5.0)) as client:
                # Check if Ollama is running
                response = await client.get(f"{self.base_url}/api/tags")
                if response.status_code == 200:
                    models = response.json().get("models", [])
                    model_names = [m.get("name", "") for m in models]
                    if self.model_name in model_names:
                        return True
                    else:
                        self.logger.warning(
                            f"Model '{self.model_name}' not found. "
                            f"Available models: {model_names}. "
                            f"Run: ollama pull {self.model_name}"
                        )
                        return False
                return False
        except Exception as e:
            self.logger.error(f"Ollama not available: {e}")
            self.logger.info(
                f"Make sure Ollama is running. Install from https://ollama.ai/ "
                f"and run: ollama pull {self.model_name}"
            )
            return False

    async def score_domain(
        self, title: str, snippet: str, query: str, icp_text: str
    ) -> Tuple[float, str, List[str], str, str]:
        """
        Score a domain using Ollama LLM.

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

            # Check if Ollama is available (first time only, then cache)
            if not hasattr(self, "_ollama_checked"):
                if not await self._check_ollama_available():
                    return (
                        0.0,
                        "Ollama not available - install and run: ollama pull llama3.2:3b",
                        ["ollama_unavailable"],
                        self.model_name,
                        prompt_fingerprint,
                    )
                self._ollama_checked = True

            try:
                payload = {
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,  # Get complete response
                    "options": {
                        "temperature": 0.0,  # Deterministic scoring
                        "num_predict": 500,  # Max tokens
                    },
                }

                async with httpx.AsyncClient(timeout=(10.0, 60.0)) as client:
                    response = await client.post(
                        self.api_url, json=payload, timeout=60.0
                    )
                    response.raise_for_status()
                    result = response.json()

                    # Ollama returns response in 'response' field
                    generated_text = result.get("response", "")

                    if not generated_text:
                        self.logger.warning("Empty response from Ollama")
                        return (
                            0.0,
                            "Empty response from Ollama",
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
                            f"Failed to parse Ollama response: {e}. "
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

            except httpx.TimeoutException:
                self.logger.error("Ollama request timeout - model may be loading")
                return (
                    0.0,
                    "Request timeout - model may be loading",
                    ["timeout"],
                    self.model_name,
                    prompt_fingerprint,
                )

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    self.logger.error(
                        f"Model '{self.model_name}' not found. "
                        f"Run: ollama pull {self.model_name}"
                    )
                    return (
                        0.0,
                        f"Model not found - run: ollama pull {self.model_name}",
                        ["model_not_found"],
                        self.model_name,
                        prompt_fingerprint,
                    )
                self.logger.error(f"Ollama API error: {e}")
                return (
                    0.0,
                    f"API error: {e}",
                    ["api_error"],
                    self.model_name,
                    prompt_fingerprint,
                )

            except Exception as e:
                self.logger.error(f"Ollama scoring failed: {e}")
                return (
                    0.0,
                    f"Scoring failed: {str(e)}",
                    ["scoring_error"],
                    self.model_name,
                    prompt_fingerprint,
                )

    async def list_available_models(self) -> List[str]:
        """
        List available Ollama models.

        Returns:
            List of available model names
        """
        try:
            async with httpx.AsyncClient(timeout=(2.0, 5.0)) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                models = response.json().get("models", [])
                return [m.get("name", "") for m in models]
        except Exception as e:
            self.logger.error(f"Failed to list models: {e}")
            return []

