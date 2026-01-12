"""
Selenium Web Crawler for Lead Sorcerer Crawl Tool.

This module provides Selenium-based web crawling to replace Firecrawl.
Uses headless Chrome/Firefox to extract company and contact information.

Authoritative specifications: BRD §273-320
"""

import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import (
    TimeoutException,
    WebDriverException,
    NoSuchElementException,
)

from .common import AsyncSemaphorePool


class SeleniumCrawler:
    """Selenium-based web crawler for extracting company and contact data."""

    def __init__(
        self,
        semaphore_pool: AsyncSemaphorePool,
        headless: bool = True,
        timeout: int = 30,
        browser: str = "chrome",
    ):
        """
        Initialize Selenium crawler.

        Args:
            semaphore_pool: Semaphore pool for rate limiting
            headless: Run browser in headless mode
            timeout: Page load timeout in seconds
            browser: Browser to use ('chrome' or 'firefox')
        """
        self.semaphore_pool = semaphore_pool
        self.headless = headless
        self.timeout = timeout
        self.browser = browser
        self.logger = logging.getLogger(__name__)
        self.driver: Optional[webdriver.Chrome] = None

    def _create_driver(self) -> webdriver.Chrome:
        """
        Create and configure Selenium WebDriver.

        Returns:
            Configured WebDriver instance
        """
        if self.browser == "chrome":
            options = ChromeOptions()
            if self.headless:
                options.add_argument("--headless")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            options.add_argument("--window-size=1920,1080")
            options.add_argument(
                "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )

            # Disable images and CSS for faster loading
            prefs = {
                "profile.managed_default_content_settings.images": 2,
                "profile.default_content_setting_values.stylesheets": 2,
            }
            options.add_experimental_option("prefs", prefs)

            try:
                driver = webdriver.Chrome(options=options)
                driver.set_page_load_timeout(self.timeout)
                return driver
            except WebDriverException as e:
                self.logger.error(f"Failed to create Chrome driver: {e}")
                raise

        else:
            raise ValueError(f"Unsupported browser: {self.browser}")

    async def extract_from_url(
        self, url: str, icp_config: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Extract company and contact data from a URL.

        Args:
            url: URL to extract from
            icp_config: Optional ICP configuration for intent analysis

        Returns:
            Extracted data dictionary matching Firecrawl format
        """
        async with self.semaphore_pool:
            try:
                # Create driver if needed
                if not self.driver:
                    self.driver = await asyncio.to_thread(self._create_driver)

                # Navigate to URL
                self.logger.info(f"🌐 Navigating to: {url}")
                await asyncio.to_thread(self.driver.get, url)

                # Wait for page to load
                try:
                    WebDriverWait(self.driver, self.timeout).until(
                        EC.presence_of_element_located((By.TAG_NAME, "body"))
                    )
                except TimeoutException:
                    self.logger.warning(f"Page load timeout for {url}")

                # Extract page content
                page_source = self.driver.page_source
                page_text = self.driver.find_element(By.TAG_NAME, "body").text

                # Extract structured data
                extracted_data = {
                    "company": self._extract_company_info(url, page_source, page_text),
                    "team_members": self._extract_team_members(url, page_source, page_text),
                }

                # Add intent analysis if ICP config provided
                if icp_config:
                    extracted_data["company"]["intent"] = self._analyze_intent(
                        page_text, icp_config
                    )

                return extracted_data

            except Exception as e:
                self.logger.error(f"Failed to extract from {url}: {e}")
                return {
                    "company": {},
                    "team_members": [],
                    "error": str(e),
                }

    def _extract_company_info(
        self, url: str, page_source: str, page_text: str
    ) -> Dict[str, Any]:
        """
        Extract company information from page.

        Args:
            url: Source URL
            page_source: HTML source
            page_text: Text content

        Returns:
            Company information dictionary
        """
        company_info = {}

        # Extract company name (from title, h1, or meta tags)
        try:
            title = self.driver.title
            if title:
                company_info["name"] = title.split("|")[0].split("-")[0].strip()
        except:
            pass

        # Try to find company name in h1
        try:
            h1_elements = self.driver.find_elements(By.TAG_NAME, "h1")
            if h1_elements and not company_info.get("name"):
                company_info["name"] = h1_elements[0].text.strip()
        except:
            pass

        # Extract description (from meta description or first paragraph)
        try:
            meta_desc = self.driver.find_element(
                By.CSS_SELECTOR, 'meta[name="description"]'
            )
            company_info["description"] = meta_desc.get_attribute("content")
        except:
            # Fallback: use first paragraph
            try:
                paragraphs = self.driver.find_elements(By.TAG_NAME, "p")
                if paragraphs:
                    company_info["description"] = paragraphs[0].text[:500]
            except:
                pass

        # Extract industry keywords (from meta keywords or page content)
        industry_keywords = self._extract_industry_keywords(page_text)
        if industry_keywords:
            company_info["specialties"] = industry_keywords[:5]

        # Extract location information
        location_info = self._extract_location_info(page_text)
        if location_info:
            company_info["hq_location"] = location_info

        # Extract employee count
        employee_count = self._extract_employee_count(page_text)
        if employee_count:
            company_info["employee_count"] = employee_count

        # Extract founded year
        founded_year = self._extract_founded_year(page_text)
        if founded_year:
            company_info["founded_year"] = founded_year

        # Extract revenue information
        revenue = self._extract_revenue(page_text)
        if revenue:
            company_info["revenue_range"] = revenue

        return company_info

    def _extract_team_members(
        self, url: str, page_source: str, page_text: str
    ) -> List[Dict[str, Any]]:
        """
        Extract team member information from page.

        Args:
            url: Source URL
            page_source: HTML source
            page_text: Text content

        Returns:
            List of team member dictionaries
        """
        team_members = []

        # Look for common team page patterns
        team_patterns = [
            "team",
            "about",
            "leadership",
            "executives",
            "staff",
            "people",
        ]

        # Try to find team page links
        try:
            links = self.driver.find_elements(By.TAG_NAME, "a")
            team_urls = []
            for link in links:
                href = link.get_attribute("href")
                text = link.text.lower()
                if href and any(pattern in text for pattern in team_patterns):
                    full_url = urljoin(url, href)
                    team_urls.append(full_url)

            # Visit team page if found
            if team_urls:
                team_url = team_urls[0]
                try:
                    self.driver.get(team_url)
                    WebDriverWait(self.driver, 10).until(
                        EC.presence_of_element_located((By.TAG_NAME, "body"))
                    )
                    page_text = self.driver.find_element(By.TAG_NAME, "body").text
                except:
                    pass

        except:
            pass

        # Extract names and roles from page
        # Look for common patterns like "Name - Role" or "Role: Name"
        name_role_patterns = [
            r"([A-Z][a-z]+ [A-Z][a-z]+)\s*[-–—]\s*([^,\n]+)",
            r"([A-Z][a-z]+ [A-Z][a-z]+)\s*,\s*([^,\n]+)",
        ]

        for pattern in name_role_patterns:
            matches = re.finditer(pattern, page_text)
            for match in matches:
                name = match.group(1).strip()
                role = match.group(2).strip()

                # Filter out common false positives
                if len(name.split()) >= 2 and len(role) > 3:
                    team_member = {
                        "name": name,
                        "role": role,
                        "email": None,
                        "phone": None,
                        "decision_maker": self._is_decision_maker(role),
                    }
                    team_members.append(team_member)

                    # Limit to 10 members
                    if len(team_members) >= 10:
                        break

            if len(team_members) >= 10:
                break

        return team_members[:10]

    def _extract_industry_keywords(self, text: str) -> List[str]:
        """Extract industry keywords from text."""
        # Simple keyword extraction (can be enhanced with NLP)
        keywords = []
        common_industries = [
            "technology",
            "software",
            "healthcare",
            "finance",
            "manufacturing",
            "retail",
            "education",
            "consulting",
        ]

        text_lower = text.lower()
        for industry in common_industries:
            if industry in text_lower:
                keywords.append(industry.capitalize())

        return keywords

    def _extract_location_info(self, text: str) -> Optional[str]:
        """Extract location information from text."""
        # Look for common location patterns
        location_patterns = [
            r"([A-Z][a-z]+(?:,\s*[A-Z]{2})?(?:\s+[0-9]{5})?)",
            r"Headquarters[:\s]+([^,\n]+)",
            r"HQ[:\s]+([^,\n]+)",
            r"Located in ([^,\n]+)",
        ]

        for pattern in location_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()

        return None

    def _extract_employee_count(self, text: str) -> Optional[str]:
        """Extract employee count from text."""
        patterns = [
            r"(\d+(?:,\d+)?)\s*employees",
            r"employ(?:ee|ing)\s*(\d+(?:,\d+)?)",
            r"team of\s*(\d+(?:,\d+)?)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1)

        return None

    def _extract_founded_year(self, text: str) -> Optional[int]:
        """Extract founded year from text."""
        patterns = [
            r"founded\s+(?:in\s+)?(\d{4})",
            r"established\s+(?:in\s+)?(\d{4})",
            r"since\s+(\d{4})",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                try:
                    year = int(match.group(1))
                    if 1800 <= year <= 2100:
                        return year
                except:
                    pass

        return None

    def _extract_revenue(self, text: str) -> Optional[str]:
        """Extract revenue information from text."""
        patterns = [
            r"revenue[:\s]+([^,\n]+)",
            r"annual revenue[:\s]+([^,\n]+)",
            r"\$([0-9.]+)\s*(?:million|billion|M|B)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()

        return None

    def _is_decision_maker(self, role: str) -> bool:
        """Determine if role is a decision maker."""
        decision_maker_keywords = [
            "ceo",
            "president",
            "founder",
            "owner",
            "director",
            "manager",
            "vp",
            "vice president",
            "chief",
            "head",
            "lead",
        ]

        role_lower = role.lower()
        return any(keyword in role_lower for keyword in decision_maker_keywords)

    def _analyze_intent(
        self, page_text: str, icp_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Analyze business intent from page content.

        Args:
            page_text: Page text content
            icp_config: ICP configuration

        Returns:
            Intent analysis dictionary
        """
        intent_config = icp_config.get("intent_config", {})
        if not intent_config:
            return {
                "business_intent_score": 0.5,
                "intent_signals": [],
                "intent_category": "low",
            }

        # Simple keyword-based intent analysis
        text_lower = page_text.lower()
        signals = []
        score = 0.5  # Base score

        # Check for high intent signals
        high_intent = intent_config.get("intent_signals", {}).get("high_intent", [])
        for signal in high_intent:
            if signal.lower() in text_lower:
                signals.append(signal)
                score += 0.2

        # Check for medium intent signals
        medium_intent = intent_config.get("intent_signals", {}).get(
            "medium_intent", []
        )
        for signal in medium_intent:
            if signal.lower() in text_lower:
                signals.append(signal)
                score += 0.1

        # Check for low intent signals
        low_intent = intent_config.get("intent_signals", {}).get("low_intent", [])
        for signal in low_intent:
            if signal.lower() in text_lower:
                signals.append(signal)
                score -= 0.2

        # Cap score between 0 and 1
        score = max(0.0, min(1.0, score))

        # Determine category
        if score >= 0.7:
            category = "high"
        elif score >= 0.4:
            category = "medium"
        else:
            category = "low"

        return {
            "business_intent_score": round(score, 2),
            "intent_signals": signals[:5],
            "intent_category": category,
        }

    def close(self):
        """Close the WebDriver."""
        if self.driver:
            try:
                self.driver.quit()
            except:
                pass
            self.driver = None

    async def __aenter__(self):
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        self.close()

