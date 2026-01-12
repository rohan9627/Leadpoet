"""
Multi-Key ScrapingDog Client with Automatic Key Rotation

This module provides ScrapingDog integration with support for multiple API keys
and automatic rotation when credits are exhausted.

Features:
- Automatic key rotation when credits exhausted
- Per-key credit tracking
- Daily reset handling per key
- Load balancing across keys
- Retry logic with exponential backoff
- Request rate limiting (min delay between requests)

Authoritative specifications: BRD §226-280
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from dataclasses import dataclass

import httpx

from .common import AsyncSemaphorePool


@dataclass
class ScrapingDogKey:
    """Represents a ScrapingDog API key with usage tracking."""
    key: str
    total_credits_used: int = 0
    daily_credits_used: int = 0
    daily_reset_time: datetime = None
    is_exhausted: bool = False
    exhausted_at: Optional[datetime] = None
    total_requests: int = 0
    failed_requests: int = 0
    is_active: bool = True
    
    def __post_init__(self):
        if self.daily_reset_time is None:
            self.daily_reset_time = datetime.now().replace(hour=0, minute=0, second=0)


class MultiKeyScrapingDogClient:
    """
    ScrapingDog client with multiple API keys and automatic rotation.
    
    Automatically rotates through API keys when credits are exhausted,
    tracks credit usage per key, and provides load balancing.
    """

    def __init__(
        self,
        api_keys: List[str],
        semaphore_pool: AsyncSemaphorePool,
        max_credits_per_key: int = 1000,  # Free tier: 1000 credits per key
        credits_per_request: int = 5,
        rotation_strategy: str = "round_robin",  # or "least_used"
        min_delay_between_requests: float = 2.0,
        max_retries: int = 3,
        retry_delay_base: float = 5.0,
        request_timeout: float = 30.0,
    ):
        if not api_keys:
            raise ValueError("At least one API key is required")

        self.semaphore_pool = semaphore_pool
        self.max_credits_per_key = max_credits_per_key
        self.credits_per_request = credits_per_request
        self.rotation_strategy = rotation_strategy
        self.base_url = "https://api.scrapingdog.com/google"
        self.logger = logging.getLogger(__name__)

        self.min_delay_between_requests = min_delay_between_requests
        self.max_retries = max_retries
        self.retry_delay_base = retry_delay_base
        self.request_timeout = request_timeout
        self.last_request_time: Optional[datetime] = None
        self.request_lock = asyncio.Lock()

        self.keys: List[ScrapingDogKey] = [
            ScrapingDogKey(key=key) for key in api_keys
        ]
        self.current_key_index = 0
        self.key_stats: Dict[str, Dict[str, Any]] = {}

    async def _wait_if_needed(self):
        """Wait if needed to respect min_delay_between_requests."""
        async with self.request_lock:
            if self.last_request_time:
                elapsed = (datetime.now() - self.last_request_time).total_seconds()
                if elapsed < self.min_delay_between_requests:
                    wait_time = self.min_delay_between_requests - elapsed
                    self.logger.debug(f"⏳ Waiting {wait_time:.2f}s before next request")
                    await asyncio.sleep(wait_time)
            self.last_request_time = datetime.now()

    def _check_and_reset_daily_counter(self, key: ScrapingDogKey):
        """Check if new day and reset daily credit counter for a key."""
        now = datetime.now()
        if now >= key.daily_reset_time + timedelta(days=1):
            key.daily_credits_used = 0
            key.daily_reset_time = now.replace(hour=0, minute=0, second=0)
            key.is_exhausted = False
            key.exhausted_at = None
            self.logger.info(f"🔄 Daily reset for key {key.key[:8]}...")

    def _get_next_available_key(self) -> Optional[ScrapingDogKey]:
        """
        Get next available API key based on rotation strategy.
        
        Returns:
            Available ScrapingDogKey or None if all keys are exhausted
        """
        now = datetime.now()
        
        # Check and reset daily counters
        for key in self.keys:
            self._check_and_reset_daily_counter(key)
        
        # Filter active keys that are not exhausted
        available_keys = [
            key for key in self.keys
            if key.is_active and not key.is_exhausted
            and key.daily_credits_used < self.max_credits_per_key
        ]
        
        if not available_keys:
            # All keys exhausted, check if any will reset soon
            soonest_reset = min(
                (key.daily_reset_time + timedelta(days=1) for key in self.keys),
                default=None
            )
            if soonest_reset:
                wait_hours = (soonest_reset - now).total_seconds() / 3600
                self.logger.warning(
                    f"⚠️ All keys exhausted. Next reset in {wait_hours:.1f} hours"
                )
            return None
        
        if self.rotation_strategy == "round_robin":
            # Round robin: cycle through available keys
            key = available_keys[self.current_key_index % len(available_keys)]
            self.current_key_index = (self.current_key_index + 1) % len(available_keys)
            return key
        
        elif self.rotation_strategy == "least_used":
            # Least used: pick key with lowest daily_credits_used
            return min(available_keys, key=lambda k: k.daily_credits_used)
        
        else:
            # Default to round robin
            key = available_keys[self.current_key_index % len(available_keys)]
            self.current_key_index = (self.current_key_index + 1) % len(available_keys)
            return key

    def _record_credit_usage(self, key: ScrapingDogKey, credits: int):
        """Record credit usage for a key."""
        key.daily_credits_used += credits
        key.total_credits_used += credits
        key.total_requests += 1
        
        # Check if key is exhausted
        if key.daily_credits_used >= self.max_credits_per_key:
            key.is_exhausted = True
            key.exhausted_at = datetime.now()
            self.logger.warning(
                f"⚠️ Key {key.key[:8]}... exhausted: "
                f"{key.daily_credits_used}/{self.max_credits_per_key} credits used"
            )
        
        # Log usage if approaching limit
        elif key.daily_credits_used >= self.max_credits_per_key * 0.8:
            self.logger.warning(
                f"⚠️ Key {key.key[:8]}... at {key.daily_credits_used}/{self.max_credits_per_key} "
                f"({key.daily_credits_used/self.max_credits_per_key*100:.1f}%)"
            )

    async def search(
        self, query: str, page: int = 1, num_results: int = 10
    ) -> Dict[str, Any]:
        """
        Perform Google search using ScrapingDog with automatic key rotation.
        
        Args:
            query: Search query
            page: Page number (1-based)
            num_results: Number of results per page (default: 10, max: 100)
        
        Returns:
            Search results dictionary matching GSE format
        
        Raises:
            ValueError: If all keys are exhausted
            httpx.HTTPError: If API request fails after all retries
        """
        # Wait if needed to respect rate limits
        await self._wait_if_needed()
        
        # Get available key
        key = self._get_next_available_key()
        if not key:
            raise ValueError(
                f"All ScrapingDog keys exhausted. "
                f"Total credits used across all keys: "
                f"{sum(k.daily_credits_used for k in self.keys)}"
            )
        
        # Retry logic with exponential backoff
        last_exception = None
        for attempt in range(self.max_retries):
            try:
                async with self.semaphore_pool:
                    params = {
                        "api_key": key.key,
                        "query": query,
                        "page": page,
                        "results": num_results,
                    }
                    
                    async with httpx.AsyncClient(timeout=self.request_timeout) as client:
                        response = await client.get(self.base_url, params=params)
                        response.raise_for_status()
                        scrapingdog_data = response.json()
                        
                        # Record credit usage
                        self._record_credit_usage(key, self.credits_per_request)
                        
                        # Transform ScrapingDog response to match GSE format
                        return self._transform_response(scrapingdog_data, query, page)
            
            except httpx.HTTPStatusError as e:
                last_exception = e
                if e.response.status_code == 429:
                    # Rate limit - mark key as exhausted temporarily
                    self.logger.warning(
                        f"⚠️ Rate limit hit for key {key.key[:8]}... "
                        f"Switching to next key"
                    )
                    key.is_exhausted = True
                    key.exhausted_at = datetime.now()
                    # Try next key
                    key = self._get_next_available_key()
                    if not key:
                        raise ValueError("All keys rate limited")
                    continue
                
                elif e.response.status_code == 402:
                    # Credits exhausted - mark key as exhausted
                    self.logger.error(
                        f"❌ Credits exhausted for key {key.key[:8]}..."
                    )
                    key.is_exhausted = True
                    key.exhausted_at = datetime.now()
                    key.failed_requests += 1
                    # Try next key
                    key = self._get_next_available_key()
                    if not key:
                        raise ValueError("All keys exhausted")
                    continue
                
                # Other HTTP errors - retry with backoff
                if attempt < self.max_retries - 1:
                    wait_time = self.retry_delay_base * (2 ** attempt)
                    self.logger.warning(
                        f"⚠️ HTTP {e.response.status_code} error, retrying in {wait_time}s..."
                    )
                    await asyncio.sleep(wait_time)
                    continue
                raise
            
            except Exception as e:
                last_exception = e
                key.failed_requests += 1
                if attempt < self.max_retries - 1:
                    wait_time = self.retry_delay_base * (2 ** attempt)
                    self.logger.warning(
                        f"⚠️ Request failed: {e}, retrying in {wait_time}s..."
                    )
                    await asyncio.sleep(wait_time)
                    continue
                self.logger.error(f"❌ ScrapingDog search failed after {self.max_retries} attempts: {e}")
                raise
        
        # If we get here, all retries failed
        raise last_exception or Exception("Unknown error")

    def _transform_response(
        self, scrapingdog_data: Dict[str, Any], query: str, page: int
    ) -> Dict[str, Any]:
        """
        Transform ScrapingDog response to match GSE format.
        
        Args:
            scrapingdog_data: Raw ScrapingDog response
            query: Original search query
            page: Page number
        
        Returns:
            Transformed response matching GSE format
        """
        items = []
        
        # Extract organic results from ScrapingDog response
        organic_results = scrapingdog_data.get("organic", []) or scrapingdog_data.get(
            "results", []
        )
        
        for idx, result in enumerate(organic_results, 1):
            # Calculate rank (1-based, accounting for pagination)
            rank = (page - 1) * 10 + idx
            
            item = {
                "title": result.get("title", ""),
                "link": result.get("link", "") or result.get("url", ""),
                "snippet": result.get("snippet", "")
                or result.get("description", "")
                or result.get("text", ""),
                "rank": rank,
            }
            
            # Add additional fields if available
            if "displayed_link" in result:
                item["displayLink"] = result["displayed_link"]
            elif "domain" in result:
                item["displayLink"] = result["domain"]
            
            items.append(item)
        
        # Build GSE-compatible response
        transformed = {
            "items": items,
            "searchInformation": {
                "totalResults": str(
                    scrapingdog_data.get("total_results", len(items))
                ),
                "formattedTotalResults": str(
                    scrapingdog_data.get("total_results", len(items))
                ),
            },
        }
        
        return transformed

    def get_key_stats(self) -> Dict[str, Any]:
        """
        Get statistics for all keys.
        
        Returns:
            Dictionary with key statistics
        """
        now = datetime.now()
        
        stats = {
            "total_keys": len(self.keys),
            "active_keys": sum(1 for k in self.keys if k.is_active and not k.is_exhausted),
            "exhausted_keys": sum(1 for k in self.keys if k.is_exhausted),
            "total_credits_used": sum(k.daily_credits_used for k in self.keys),
            "total_requests": sum(k.total_requests for k in self.keys),
            "total_failed_requests": sum(k.failed_requests for k in self.keys),
            "keys": []
        }
        
        for key in self.keys:
            self._check_and_reset_daily_counter(key)
            
            hours_until_reset = (
                (key.daily_reset_time + timedelta(days=1) - now).total_seconds() / 3600
            )
            
            stats["keys"].append({
                "key_prefix": key.key[:8] + "...",
                "daily_credits_used": key.daily_credits_used,
                "max_credits_per_key": self.max_credits_per_key,
                "credits_remaining": max(0, self.max_credits_per_key - key.daily_credits_used),
                "usage_percent": (key.daily_credits_used / self.max_credits_per_key * 100) if self.max_credits_per_key > 0 else 0,
                "total_credits_used": key.total_credits_used,
                "total_requests": key.total_requests,
                "failed_requests": key.failed_requests,
                "is_exhausted": key.is_exhausted,
                "is_active": key.is_active,
                "hours_until_reset": max(0, hours_until_reset),
            })
        
        return stats

    def get_credit_stats(self) -> Dict[str, Any]:
        """
        Get overall credit usage statistics (for compatibility with single-key client).
        
        Returns:
            Dictionary with credit usage information
        """
        stats = self.get_key_stats()
        total_credits = sum(k.daily_credits_used for k in self.keys)
        max_total_credits = self.max_credits_per_key * len(self.keys)
        
        return {
            "daily_credits_used": total_credits,
            "max_credits_per_day": max_total_credits,
            "daily_usage_percent": (total_credits / max_total_credits * 100) if max_total_credits > 0 else 0,
            "total_credits_used": sum(k.total_credits_used for k in self.keys),
            "credits_remaining_today": max(0, max_total_credits - total_credits),
            "credits_per_request": self.credits_per_request,
            "active_keys": stats["active_keys"],
            "total_keys": stats["total_keys"],
        }

