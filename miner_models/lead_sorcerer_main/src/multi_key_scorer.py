"""
Multi-Key LLM Scorer with Automatic Key Rotation

This module provides LLM scoring with support for multiple API keys and
automatic rotation when rate limits are encountered.

Supports:
- HuggingFace Inference API
- OpenRouter API
- Any OpenAI-compatible API

Features:
- Automatic key rotation on rate limits
- Key health tracking
- Load balancing across keys
- Fallback mechanisms
- Usage statistics per key

Authoritative specifications: BRD §226-280
"""

import asyncio
import hashlib
import json
import logging
import re
import time
from typing import List, Tuple, Optional, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx

from .common import AsyncSemaphorePool


@dataclass
class APIKey:
    """Represents an API key with usage tracking."""
    key: str
    provider: str  # 'huggingface', 'openrouter', 'openai'
    last_used: Optional[datetime] = None
    rate_limit_until: Optional[datetime] = None
    total_requests: int = 0
    failed_requests: int = 0
    is_active: bool = True
    cooldown_seconds: int = 60  # Cooldown after rate limit


class MultiKeyScorer:
    """
    LLM scorer with multiple API keys and automatic rotation.
    
    Automatically rotates through API keys when rate limits are hit,
    tracks key health, and provides load balancing.
    """

    def __init__(
        self,
        api_keys: List[str],
        semaphore_pool: AsyncSemaphorePool,
        provider: str = "huggingface",
        model_name: str = "meta-llama/Llama-3.2-3B-Instruct",
        rotation_strategy: str = "round_robin",  # or "least_used"
    ):
        """
        Initialize multi-key scorer.

        Args:
            api_keys: List of API keys to rotate through
            semaphore_pool: Semaphore pool for rate limiting
            provider: API provider ('huggingface', 'openrouter', 'openai')
            model_name: Model to use
            rotation_strategy: 'round_robin' or 'least_used'
        """
        if not api_keys:
            raise ValueError("At least one API key is required")

        self.semaphore_pool = semaphore_pool
        self.provider = provider.lower()
        self.model_name = model_name
        self.rotation_strategy = rotation_strategy
        self.logger = logging.getLogger(__name__)

        # Initialize API keys
        self.keys: List[APIKey] = [
            APIKey(key=key, provider=self.provider) for key in api_keys
        ]
        self.current_key_index = 0
        self.key_stats: Dict[str, Dict[str, Any]] = {}

        # Provider-specific configuration
        self._setup_provider()

    def _setup_provider(self):
        """Setup provider-specific URLs and configurations."""
        if self.provider == "huggingface":
            self.base_url_template = "https://api-inference.huggingface.co/models/{model}"
            self.base_url = self.base_url_template.format(model=self.model_name)
        elif self.provider == "openrouter":
            self.base_url = "https://openrouter.ai/api/v1/chat/completions"
        elif self.provider == "openai":
            self.base_url = "https://api.openai.com/v1/chat/completions"
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")

    def _get_next_key(self) -> Optional[APIKey]:
        """
        Get next available API key based on rotation strategy.

        Returns:
            Available APIKey or None if all keys are rate limited
        """
        now = datetime.now()

        # Filter active keys that are not rate limited
        available_keys = [
            key
            for key in self.keys
            if key.is_active
            and (
                key.rate_limit_until is None
                or key.rate_limit_until < now
            )
        ]

        if not available_keys:
            # All keys are rate limited, check if any will be available soon
            soonest_available = min(
                (
                    key.rate_limit_until
                    for key in self.keys
                    if key.rate_limit_until is not None
                ),
                default=None,
            )
            if soonest_available:
                wait_seconds = (soonest_available - now).total_seconds()
                self.logger.warning(
                    f"All keys rate limited. Next available in {wait_seconds:.0f}s"
                )
            return None

        if self.rotation_strategy == "round_robin":
            # Round robin: cycle through available keys
            key = available_keys[self.current_key_index % len(available_keys)]
            self.current_key_index = (self.current_key_index + 1) % len(available_keys)
            return key

        elif self.rotation_strategy == "least_used":
            # Least used: use key with fewest requests
            key = min(available_keys, key=lambda k: k.total_requests)
            return key

        else:
            # Default: first available
            return available_keys[0]

    def _mark_key_rate_limited(self, key: APIKey, retry_after: Optional[int] = None):
        """
        Mark a key as rate limited.

        Args:
            key: The APIKey to mark
            retry_after: Seconds to wait before retrying (from Retry-After header)
        """
        cooldown = retry_after or key.cooldown_seconds
        key.rate_limit_until = datetime.now() + timedelta(seconds=cooldown)
        self.logger.warning(
            f"Key {key.key[:10]}... rate limited. Cooldown: {cooldown}s"
        )

    def _build_scoring_prompt(
        self, title: str, snippet: str, query: str, icp_text: str
    ) -> str:
        """Build scoring prompt for LLM."""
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

    async def _call_huggingface(
        self, key: APIKey, prompt: str
    ) -> Tuple[Optional[str], Optional[int]]:
        """
        Call HuggingFace API.

        Returns:
            Tuple of (response_text, retry_after_seconds)
        """
        headers = {
            "Authorization": f"Bearer {key.key}",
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

        try:
            async with httpx.AsyncClient(timeout=(10.0, 60.0)) as client:
                response = await client.post(
                    self.base_url, headers=headers, json=payload
                )

                # Check for rate limit
                if response.status_code == 429:
                    retry_after = int(
                        response.headers.get("Retry-After", key.cooldown_seconds)
                    )
                    return None, retry_after

                # Check for model loading (503)
                if response.status_code == 503:
                    # Model is loading, wait and retry with same key
                    await asyncio.sleep(5)
                    return await self._call_huggingface(key, prompt)

                response.raise_for_status()
                result = response.json()

                # Extract text from response
                if isinstance(result, list) and len(result) > 0:
                    return result[0].get("generated_text", ""), None
                elif isinstance(result, dict):
                    return result.get("generated_text", ""), None
                else:
                    return str(result), None

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                retry_after = int(
                    e.response.headers.get("Retry-After", key.cooldown_seconds)
                )
                return None, retry_after
            raise

    async def _call_openrouter(
        self, key: APIKey, prompt: str
    ) -> Tuple[Optional[str], Optional[int]]:
        """
        Call OpenRouter API.

        Returns:
            Tuple of (response_text, retry_after_seconds)
        """
        headers = {
            "Authorization": f"Bearer {key.key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://leadpoet.com",  # Optional
            "X-Title": "Leadpoet Miner",  # Optional
        }

        payload = {
            "model": self.model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": 500,
        }

        try:
            async with httpx.AsyncClient(timeout=(10.0, 60.0)) as client:
                response = await client.post(
                    self.base_url, headers=headers, json=payload
                )

                if response.status_code == 429:
                    retry_after = int(
                        response.headers.get("Retry-After", key.cooldown_seconds)
                    )
                    return None, retry_after

                response.raise_for_status()
                result = response.json()

                return (
                    result.get("choices", [{}])[0]
                    .get("message", {})
                    .get("content", ""),
                    None,
                )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                retry_after = int(
                    e.response.headers.get("Retry-After", key.cooldown_seconds)
                )
                return None, retry_after
            raise

    async def score_domain(
        self, title: str, snippet: str, query: str, icp_text: str
    ) -> Tuple[float, str, List[str], str, str]:
        """
        Score a domain using LLM with automatic key rotation.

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

            max_retries = len(self.keys)  # Try all keys before giving up
            last_error = None

            for attempt in range(max_retries):
                key = self._get_next_key()

                if key is None:
                    if attempt == 0:
                        self.logger.error("No available API keys")
                    else:
                        self.logger.error(
                            f"All keys exhausted after {attempt} attempts"
                        )
                    break

                self.logger.debug(f"Using key {key.key[:10]}... (attempt {attempt + 1})")

                try:
                    # Call appropriate provider
                    if self.provider == "huggingface":
                        response_text, retry_after = await self._call_huggingface(
                            key, prompt
                        )
                    elif self.provider == "openrouter":
                        response_text, retry_after = await self._call_openrouter(
                            key, prompt
                        )
                    else:
                        raise ValueError(f"Unsupported provider: {self.provider}")

                    # Check for rate limit
                    if retry_after is not None:
                        self._mark_key_rate_limited(key, retry_after)
                        continue  # Try next key

                    if not response_text:
                        key.failed_requests += 1
                        continue  # Try next key

                    # Success - update key stats
                    key.last_used = datetime.now()
                    key.total_requests += 1

                    # Parse response
                    try:
                        json_match = re.search(r"\{.*\}", response_text, re.DOTALL)
                        if json_match:
                            parsed = json.loads(json_match.group(0))
                        else:
                            parsed = json.loads(response_text)

                        score = float(parsed.get("score", 0.0))
                        reason = parsed.get("reason", "No reason provided")
                        flags = parsed.get("flags", [])

                        score = max(0.0, min(1.0, score))

                        return (
                            score,
                            reason,
                            flags,
                            self.model_name,
                            prompt_fingerprint,
                        )

                    except (json.JSONDecodeError, ValueError, KeyError) as e:
                        self.logger.warning(
                            f"Failed to parse response from key {key.key[:10]}...: {e}"
                        )
                        # Try to extract score from text
                        score_match = re.search(
                            r'"score":\s*([0-9.]+)', response_text
                        )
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

                        key.failed_requests += 1
                        continue  # Try next key

                except Exception as e:
                    last_error = e
                    self.logger.warning(
                        f"Error with key {key.key[:10]}...: {e}. Trying next key..."
                    )
                    key.failed_requests += 1
                    continue  # Try next key

            # All keys failed
            error_msg = (
                f"All {len(self.keys)} keys failed. Last error: {last_error}"
                if last_error
                else "All keys exhausted"
            )
            self.logger.error(error_msg)
            return (
                0.0,
                error_msg,
                ["all_keys_failed"],
                self.model_name,
                prompt_fingerprint,
            )

    def get_key_stats(self) -> Dict[str, Any]:
        """
        Get statistics about API key usage.

        Returns:
            Dictionary with key statistics
        """
        now = datetime.now()
        active_keys = sum(1 for k in self.keys if k.is_active)
        available_keys = sum(
            1
            for k in self.keys
            if k.is_active
            and (k.rate_limit_until is None or k.rate_limit_until < now)
        )

        total_requests = sum(k.total_requests for k in self.keys)
        total_failed = sum(k.failed_requests for k in self.keys)

        key_details = []
        for idx, key in enumerate(self.keys):
            is_rate_limited = (
                key.rate_limit_until is not None and key.rate_limit_until > now
            )
            key_details.append(
                {
                    "index": idx,
                    "key_preview": f"{key.key[:10]}...",
                    "total_requests": key.total_requests,
                    "failed_requests": key.failed_requests,
                    "success_rate": (
                        (key.total_requests - key.failed_requests) / key.total_requests
                        if key.total_requests > 0
                        else 0.0
                    ),
                    "is_active": key.is_active,
                    "is_rate_limited": is_rate_limited,
                    "rate_limit_until": (
                        key.rate_limit_until.isoformat()
                        if key.rate_limit_until
                        else None
                    ),
                    "last_used": (
                        key.last_used.isoformat() if key.last_used else None
                    ),
                }
            )

        return {
            "total_keys": len(self.keys),
            "active_keys": active_keys,
            "available_keys": available_keys,
            "rate_limited_keys": len(self.keys) - available_keys,
            "total_requests": total_requests,
            "total_failed": total_failed,
            "overall_success_rate": (
                (total_requests - total_failed) / total_requests
                if total_requests > 0
                else 0.0
            ),
            "rotation_strategy": self.rotation_strategy,
            "provider": self.provider,
            "key_details": key_details,
        }

    def reset_key(self, key_index: int):
        """Reset a key's rate limit status."""
        if 0 <= key_index < len(self.keys):
            self.keys[key_index].rate_limit_until = None
            self.keys[key_index].failed_requests = 0
            self.logger.info(f"Reset key {key_index}")

    def deactivate_key(self, key_index: int):
        """Deactivate a key (temporarily remove from rotation)."""
        if 0 <= key_index < len(self.keys):
            self.keys[key_index].is_active = False
            self.logger.info(f"Deactivated key {key_index}")

    def activate_key(self, key_index: int):
        """Activate a key (add back to rotation)."""
        if 0 <= key_index < len(self.keys):
            self.keys[key_index].is_active = True
            self.logger.info(f"Activated key {key_index}")

