"""
Example Integration Script for ScrapingDog, Groq, and Selenium

This script demonstrates how to use all three APIs together to extract
lead data in JSON format matching the unified_lead_record.json schema.

APIs Used:
1. ScrapingDog - Google Search (replaces SerpAPI/GSE)
2. Groq - LLM Scoring (replaces OpenRouter/HuggingFace)
3. Selenium - Web Crawling (replaces Firecrawl)
"""

import asyncio
import json
import os
from typing import Dict, Any

from .scrapingdog_client import ScrapingDogClient
from .multi_key_scrapingdog_client import MultiKeyScrapingDogClient
from .groq_scorer import GroqScorer
from .huggingface_scorer import HuggingFaceScorer
from .ollama_scorer import OllamaScorer
from .multi_key_scorer import MultiKeyScorer
from .selenium_crawler import SeleniumCrawler
from .common import AsyncSemaphorePool, PermitManager, normalize_domain, now_z, generate_lead_id


async def example_lead_generation_pipeline():
    """
    Complete example of lead generation using all three APIs.
    
    This demonstrates:
    1. ScrapingDog for domain discovery
    2. Groq for ICP scoring (ultra-fast, free tier)
    3. Selenium for company data extraction
    """
    
    # Initialize semaphore pools for rate limiting
    search_pool = AsyncSemaphorePool(PermitManager(max_permits=3))
    scoring_pool = AsyncSemaphorePool(PermitManager(max_permits=2))
    crawl_pool = AsyncSemaphorePool(PermitManager(max_permits=1))
    
    # Initialize API clients
    # Check if using multi-key ScrapingDog
    use_multi_key_scrapingdog = os.environ.get("USE_MULTI_KEY_SCRAPINGDOG", "false").lower() == "true"
    
    if use_multi_key_scrapingdog:
        # Multi-Key ScrapingDog: Multiple free tier keys with rotation
        scrapingdog_keys_str = os.environ.get("SCRAPINGDOG_KEYS", "")
        if scrapingdog_keys_str:
            scrapingdog_keys = [key.strip() for key in scrapingdog_keys_str.split(",")]
        else:
            # Or use individual variables
            scrapingdog_keys = [
                key for key in [
                    os.environ.get("SCRAPINGDOG_KEY_1", ""),
                    os.environ.get("SCRAPINGDOG_KEY_2", ""),
                    os.environ.get("SCRAPINGDOG_KEY_3", ""),
                    os.environ.get("SCRAPINGDOG_KEY_4", ""),
                ] if key
            ]
        
        if not scrapingdog_keys:
            raise ValueError("No ScrapingDog keys found. Set SCRAPINGDOG_KEYS or SCRAPINGDOG_KEY_1, etc.")
        
        scrapingdog = MultiKeyScrapingDogClient(
            api_keys=scrapingdog_keys,
            semaphore_pool=search_pool,
            max_credits_per_key=int(os.environ.get("SCRAPINGDOG_MAX_CREDITS_PER_KEY", "1000")),  # Free tier: 1000 credits
            credits_per_request=int(os.environ.get("SCRAPINGDOG_CREDITS_PER_REQUEST", "5")),
            rotation_strategy="round_robin",
            min_delay_between_requests=float(os.environ.get("SCRAPINGDOG_MIN_DELAY_BETWEEN_REQUESTS", "2.0")),
            max_retries=int(os.environ.get("SCRAPINGDOG_MAX_RETRIES", "3")),
            retry_delay_base=float(os.environ.get("SCRAPINGDOG_RETRY_DELAY_BASE", "5.0")),
            request_timeout=float(os.environ.get("SCRAPINGDOG_REQUEST_TIMEOUT", "30.0")),
        )
        print(f"🔑 Using Multi-Key ScrapingDog ({len(scrapingdog_keys)} keys) with automatic rotation")
        
        # Display key stats
        stats = scrapingdog.get_key_stats()
        print(f"   Active keys: {stats['active_keys']}/{stats['total_keys']}")
    else:
        # Single ScrapingDog key
        scrapingdog = ScrapingDogClient(
            api_key=os.environ.get("SCRAPINGDOG_API_KEY", ""),
            semaphore_pool=search_pool,
            max_credits_per_day=int(os.environ.get("SCRAPINGDOG_MAX_CREDITS_PER_DAY", "10000")),
            credits_per_request=int(os.environ.get("SCRAPINGDOG_CREDITS_PER_REQUEST", "5"))
        )
        print("🔍 Using single ScrapingDog key")
    
    # Choose LLM provider: Groq (default, recommended), Ollama (local), or HuggingFace (fallback)
    use_ollama = os.environ.get("USE_OLLAMA", "false").lower() == "true"
    use_huggingface = os.environ.get("USE_HUGGINGFACE", "false").lower() == "true"
    use_multi_key = os.environ.get("USE_MULTI_KEY", "false").lower() == "true"
    
    if use_ollama:
        # Ollama: Local, free, no API key needed
        llm_scorer = OllamaScorer(
            semaphore_pool=scoring_pool,
            model_name="llama3.2:3b",  # Or mistral:7b, phi3:mini
            base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        )
        print("🤖 Using Ollama (local, free)")
    elif use_huggingface or use_multi_key:
        if use_multi_key:
            # MultiKey: Multiple API keys with automatic rotation
            api_keys_str = os.environ.get("HUGGINGFACE_KEYS", "")
            if api_keys_str:
                api_keys = [key.strip() for key in api_keys_str.split(",")]
            else:
                # Or use individual variables
                api_keys = [
                    key for key in [
                        os.environ.get("HUGGINGFACE_KEY_1", ""),
                        os.environ.get("HUGGINGFACE_KEY_2", ""),
                        os.environ.get("HUGGINGFACE_KEY_3", ""),
                        os.environ.get("HUGGINGFACE_KEY_4", ""),
                        os.environ.get("HUGGINGFACE_KEY_5", ""),
                    ] if key
                ]
            
            if not api_keys:
                raise ValueError("No API keys found. Set HUGGINGFACE_KEYS or HUGGINGFACE_KEY_1, etc.")
            
            llm_scorer = MultiKeyScorer(
                api_keys=api_keys,
                semaphore_pool=scoring_pool,
                provider="huggingface",
                model_name="meta-llama/Llama-3.2-3B-Instruct",
                rotation_strategy="round_robin"
            )
            print(f"🤖 Using MultiKey Scorer ({len(api_keys)} keys) with automatic rotation")
        else:
            # HuggingFace: Single API key (fallback)
            llm_scorer = HuggingFaceScorer(
                api_key=os.environ.get("HUGGINGFACE_API_KEY", ""),
                semaphore_pool=scoring_pool,
                model_name="meta-llama/Llama-3.2-3B-Instruct"
            )
            print("🤖 Using HuggingFace (single key, cloud, free tier)")
    else:
        # Groq: Default, ultra-fast, free tier (14,400 requests/day)
        groq_api_key = os.environ.get("GROQ_API_KEY", "")
        if not groq_api_key:
            raise ValueError(
                "GROQ_API_KEY not found. Get your free API key from https://console.groq.com/keys"
            )
        
        llm_scorer = GroqScorer(
            api_key=groq_api_key,
            semaphore_pool=scoring_pool,
            model_name=os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")
        )
        print("🤖 Using Groq (ultra-fast, free tier: 14,400 requests/day)")
    
    selenium = SeleniumCrawler(
        semaphore_pool=crawl_pool,
        headless=os.environ.get("SELENIUM_HEADLESS", "true").lower() == "true",
        timeout=int(os.environ.get("SELENIUM_TIMEOUT", "30")),
        browser=os.environ.get("SELENIUM_BROWSER", "chrome")
    )
    
    # Example ICP configuration
    icp_config = {
        "name": "Dental Software Companies",
        "icp_text": "We are looking for dental software companies with 50-200 employees, "
                    "based in the United States, that provide practice management solutions.",
        "threshold": 0.7,
        "queries": ["dental practice management software companies"]
    }
    
    # Step 1: Search for domains using ScrapingDog
    print("🔍 Step 1: Searching for domains using ScrapingDog...")
    query = icp_config["queries"][0]
    search_results = await scrapingdog.search(query, page=1, num_results=10)
    
    # Display credit usage
    credit_stats = scrapingdog.get_credit_stats()
    if use_multi_key_scrapingdog:
        # Multi-key stats
        key_stats = scrapingdog.get_key_stats()
        print(f"📊 Credit Usage: {credit_stats['daily_credits_used']}/{credit_stats['max_credits_per_day']} "
              f"({credit_stats['daily_usage_percent']:.1f}%)")
        print(f"   Active keys: {key_stats['active_keys']}/{key_stats['total_keys']}")
        print(f"   Total requests: {key_stats['total_requests']}")
    else:
        # Single-key stats
        print(f"📊 Credit Usage: {credit_stats['daily_credits_used']}/{credit_stats['max_credits_per_day']} "
              f"({credit_stats['daily_usage_percent']:.1f}%)")
    
    # Step 2: Score domains using Groq
    print("🤖 Step 2: Scoring domains using Groq...")
    scored_domains = []
    
    for item in search_results.get("items", [])[:5]:  # Limit to 5 for example
        domain = normalize_domain(item["link"])
        title = item["title"]
        snippet = item["snippet"]
        
        # Score the domain
        score, reason, flags, model, fingerprint = await llm_scorer.score_domain(
            title=title,
            snippet=snippet,
            query=query,
            icp_text=icp_config["icp_text"]
        )
        
        # Only process domains that pass the threshold
        if score >= icp_config["threshold"]:
            scored_domains.append({
                "domain": domain,
                "url": item["link"],
                "title": title,
                "snippet": snippet,
                "score": score,
                "reason": reason,
                "flags": flags,
                "model": model,
                "fingerprint": fingerprint
            })
            print(f"✅ {domain}: Score {score:.2f} - {reason}")
        else:
            print(f"❌ {domain}: Score {score:.2f} - Below threshold")
    
    # Step 3: Crawl top-scoring domains using Selenium
    print("\n🌐 Step 3: Crawling top domains using Selenium...")
    lead_records = []
    
    for scored_domain in scored_domains[:2]:  # Limit to 2 for example
        domain = scored_domain["domain"]
        url = scored_domain["url"]
        
        print(f"📥 Crawling {domain}...")
        
        try:
            # Extract company data
            extracted_data = await selenium.extract_from_url(url, icp_config)
            
            # Create lead record matching unified_lead_record.json schema
            lead_record = create_lead_record(
                domain=domain,
                url=url,
                search_data=scored_domain,
                extracted_data=extracted_data,
                icp_config=icp_config
            )
            
            lead_records.append(lead_record)
            print(f"✅ Successfully extracted data from {domain}")
            
        except Exception as e:
            print(f"❌ Failed to crawl {domain}: {e}")
    
    # Step 4: Output results as JSON
    print("\n📊 Final Results:")
    print(json.dumps(lead_records, indent=2))
    
    # Cleanup
    selenium.close()
    
    return lead_records


def create_lead_record(
    domain: str,
    url: str,
    search_data: Dict[str, Any],
    extracted_data: Dict[str, Any],
    icp_config: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Create a lead record matching the unified_lead_record.json schema.
    
    Args:
        domain: Normalized domain name
        url: Source URL
        search_data: Data from ScrapingDog search
        extracted_data: Data from Selenium extraction
        icp_config: ICP configuration
        
    Returns:
        Complete lead record dictionary
    """
    lead_id = generate_lead_id(domain)
    
    # Extract company data
    company_data = extracted_data.get("company", {})
    team_members = extracted_data.get("team_members", [])
    
    # Convert team members to contacts
    contacts = []
    for member in team_members:
        contact = {
            "contact_id": generate_lead_id(f"{domain}-{member.get('name', '')}"),
            "full_name": member.get("name"),
            "role": member.get("role"),
            "department": None,
            "decision_maker": member.get("decision_maker", False),
            "email": member.get("email"),
            "phone": member.get("phone"),
            "linkedin": None,
            "location": None,
            "seniority": None,
            "role_priority": None,
            "email_confidence": None,
            "email_status": [],
            "email_source": [],
            "other_links": [],
            "evidence_urls": [url]
        }
        contacts.append(contact)
    
    # Build complete lead record
    lead_record = {
        "lead_id": lead_id,
        "domain": domain,
        "company": {
            "name": company_data.get("name"),
            "description": company_data.get("description"),
            "industry": company_data.get("industry"),
            "naics_keywords": [],
            "hq_location": company_data.get("hq_location"),
            "locations": [],
            "size_hint": None,
            "socials": {
                "linkedin": None,
                "github": None,
                "twitter": None,
                "telegram": None,
                "instagram": None,
                "facebook": None,
                "youtube": None,
                "tiktok": None,
                "discord": None,
                "pinterest": None,
                "reddit": None
            },
            "careers_url": None,
            "blog_url": None,
            "tech_stack": [],
            "founded_year": company_data.get("founded_year"),
            "ownership_type": company_data.get("ownership_type"),
            "company_type": company_data.get("company_type"),
            "business_status": None,
            "hq_country": None,
            "hq_regions": [],
            "sector": None,
            "followers_count": None,
            "ticker": None,
            "exchange": None,
            "enriched_summary": None,
            "enriched_keywords": [],
            "enriched_b2b_score": None,
            "enriched_category": None,
            "number_of_locations": company_data.get("number_of_locations"),
            "employee_count": company_data.get("employee_count"),
            "revenue_range": company_data.get("revenue_range"),
            "specialties": company_data.get("specialties", []),
            "phone_numbers": [],
            "emails": [],
            "company_emails": [],
            "funding": {},
            "business_features": {},
            "metadata_title": search_data.get("title"),
            "evidence_urls": [url]
        },
        "contacts": contacts,
        "icp": {
            "pre_score": search_data.get("score"),
            "pre_reason": search_data.get("reason"),
            "pre_pass": search_data.get("score", 0) >= icp_config.get("threshold", 0.7),
            "pre_flags": search_data.get("flags", []),
            "scoring_meta": {
                "method": "llm",
                "model": search_data.get("model", "llama-3.1-8b-instant"),
                "prompt_fingerprint": search_data.get("fingerprint"),
                "temperature": 0.0
            },
            "crawl_score": None,
            "crawl_reason": None,
            "threshold": icp_config.get("threshold", 0.7),
            "filtering_strict": True
        },
        "provenance": {
            "queries": icp_config.get("queries", []),
            "discovery_evidence": [{
                "url": url,
                "title": search_data.get("title"),
                "snippet": search_data.get("snippet"),
                "query": icp_config.get("queries", [""])[0],
                "page_index": 1,
                "rank_on_page": 1,
                "fetched_at": now_z(),
                "domain": domain
            }],
            "scored_at": now_z(),
            "crawled_at": now_z(),
            "enriched_at": None,
            "next_revisit_at": None,
            "tool_versions": {
                "domain": {
                    "version": "1.0.0",
                    "schema_version": None
                },
                "crawl": {
                    "version": "1.0.0",
                    "schema_version": None
                },
                "enrich": {
                    "version": None,
                    "schema_version": None
                }
            },
            "cache": {
                "domain_cache_hit": False
            },
            "evidence_paths": {
                "domain": None,
                "crawl": None,
                "enrich": None
            }
        },
        "best_contact_id": contacts[0]["contact_id"] if contacts else None,
        "status": "crawled",
        "status_history": [
            {
                "status": "scored",
                "ts": now_z(),
                "notes": "Scored with Groq"
            },
            {
                "status": "crawled",
                "ts": now_z(),
                "notes": "Crawled with Selenium"
            }
        ],
        "audit": [
            {
                "step": "Domain",
                "notes": f"Discovered via ScrapingDog search",
                "ts": now_z()
            },
            {
                "step": "Crawl",
                "notes": f"Extracted data using Selenium",
                "ts": now_z()
            }
        ],
        "cost": {
            "domain_usd": 0.0,  # Free tier
            "crawl_usd": 0.0,   # Local execution
            "enrich_usd": 0.0,
            "total_usd": 0.0
        }
    }
    
    return lead_record


if __name__ == "__main__":
    # Run the example pipeline
    results = asyncio.run(example_lead_generation_pipeline())
    print(f"\n✅ Generated {len(results)} lead records")

