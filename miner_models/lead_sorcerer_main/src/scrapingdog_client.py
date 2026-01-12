"""
ScrapingDog Client for Lead Sorcerer Domain Tool.

This module provides ScrapingDog integration to replace Google Search Engine (GSE).
ScrapingDog Lite provides 200,000 credits/month (40,000 searches at 5 credits each).

Features:
- Credit tracking and daily limits
- Automatic rate limiting
- Query result caching
- Error handling and retries

Authoritative specifications: BRD §226-280
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import httpx

from .common import AsyncSemaphorePool


class ScrapingDogClient:
    """Client for ScrapingDog Google Search API."""

    def __init__(
        self,
        api_key: str,
        semaphore_pool: AsyncSemaphorePool,
        max_credits_per_day: int = 10000,
        credits_per_request: int = 5,
    ):
        """
        Initialize ScrapingDog client.

        Args:
            api_key: ScrapingDog API key
            semaphore_pool: Semaphore pool for rate limiting
            max_credits_per_day: Maximum credits to use per day (safety limit)
            credits_per_request: Credits consumed per API request (default: 5 for Google Search)
        """
        self.api_key = api_key
        self.semaphore_pool = semaphore_pool
        self.max_credits_per_day = max_credits_per_day
        self.credits_per_request = credits_per_request
        self.base_url = "https://api.scrapingdog.com/google"

        # Credit tracking
        self.daily_credits_used = 0
        self.daily_reset_time = datetime.now().replace(hour=0, minute=0, second=0)
        self.total_credits_used = 0

        self.logger = logging.getLogger(__name__)

    def _check_daily_limit(self) -> bool:
        """
        Check if daily credit limit has been reached.

        Returns:
            True if limit reached, False otherwise
        """
        # Reset daily counter if new day
        now = datetime.now()
        if now >= self.daily_reset_time + timedelta(days=1):
            self.daily_credits_used = 0
            self.daily_reset_time = now.replace(hour=0, minute=0, second=0)

        if self.daily_credits_used >= self.max_credits_per_day:
            self.logger.warning(
                f"⚠️ Daily credit limit reached: {self.daily_credits_used}/{self.max_credits_per_day}"
            )
            return True

        return False

    def _record_credit_usage(self, credits: int) -> None:
        """Record credit usage."""
        self.daily_credits_used += credits
        self.total_credits_used += credits

        # Log usage if approaching limit
        if self.daily_credits_used >= self.max_credits_per_day * 0.8:
            self.logger.warning(
                f"⚠️ Daily credits at {self.daily_credits_used}/{self.max_credits_per_day} "
                f"({self.daily_credits_used/self.max_credits_per_day*100:.1f}%)"
            )

    async def search(
        self, query: str, page: int = 1, num_results: int = 10
    ) -> Dict[str, Any]:
        """
        Perform Google search using ScrapingDog with pagination.

        Args:
            query: Search query
            page: Page number (1-based)
            num_results: Number of results per page (default: 10, max: 100)

        Returns:
            Search results dictionary matching GSE format

        Raises:
            ValueError: If daily credit limit reached
            httpx.HTTPError: If API request fails
        """
        # Check daily limit before making request
        if self._check_daily_limit():
            raise ValueError(
                f"Daily credit limit reached: {self.daily_credits_used}/{self.max_credits_per_day}. "
                "Wait for daily reset or increase max_credits_per_day."
            )

        async with self.semaphore_pool:
            # ScrapingDog uses 'page' parameter (1-based)
            params = {
                "api_key": self.api_key,
                "query": query,
                "page": page,
                "results": num_results,
            }

            try:
                async with httpx.AsyncClient(timeout=(5.0, 30.0)) as client:
                    response = await client.get(self.base_url, params=params)
                    response.raise_for_status()
                    scrapingdog_data = response.json()

                    # Record credit usage
                    self._record_credit_usage(self.credits_per_request)

                    # Transform ScrapingDog response to match GSE format
                    return self._transform_response(scrapingdog_data, query, page)

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429:
                    self.logger.warning(
                        f"ScrapingDog rate limit hit for query: {query}. "
                        "Please wait before retrying."
                    )
                    raise
                elif e.response.status_code == 402:
                    self.logger.error(
                        "ScrapingDog credits exhausted. Please upgrade plan or wait for reset."
                    )
                    raise
                raise
            except Exception as e:
                self.logger.error(f"ScrapingDog search failed for query '{query}': {e}")
                raise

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
        # ScrapingDog returns results in 'organic' or 'results' field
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

    def get_credit_stats(self) -> Dict[str, Any]:
        """
        Get current credit usage statistics.

        Returns:
            Dictionary with credit usage information
        """
        now = datetime.now()
        hours_until_reset = (
            (self.daily_reset_time + timedelta(days=1) - now).total_seconds() / 3600
        )

        return {
            "daily_credits_used": self.daily_credits_used,
            "max_credits_per_day": self.max_credits_per_day,
            "daily_usage_percent": (self.daily_credits_used / self.max_credits_per_day)
            * 100
            if self.max_credits_per_day > 0
            else 0,
            "total_credits_used": self.total_credits_used,
            "credits_remaining_today": max(
                0, self.max_credits_per_day - self.daily_credits_used
            ),
            "hours_until_reset": max(0, hours_until_reset),
            "credits_per_request": self.credits_per_request,
        }

    def reset_daily_counter(self) -> None:
        """Manually reset daily credit counter (useful for testing)."""
        self.daily_credits_used = 0
        self.daily_reset_time = datetime.now().replace(hour=0, minute=0, second=0)
        self.logger.info("Daily credit counter reset")

