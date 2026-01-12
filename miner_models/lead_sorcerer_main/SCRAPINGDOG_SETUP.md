# ScrapingDog Setup Guide for Leadpoet

## Quick Start

### 1. Get ScrapingDog API Key

1. Sign up at https://www.scrapingdog.com/
2. Choose **Lite Plan** ($40/month) - Recommended for mining
3. Get your API key from the dashboard

### 2. Set Environment Variable

```bash
export SCRAPINGDOG_API_KEY="your_api_key_here"
```

### 3. Install Dependencies

```bash
pip install httpx  # Already included in requirements
```

### 4. Use in Your Code

```python
from src.scrapingdog_client import ScrapingDogClient
from src.common import AsyncSemaphorePool, PermitManager

# Initialize
search_pool = AsyncSemaphorePool(PermitManager(max_permits=5))
client = ScrapingDogClient(
    api_key=os.environ.get("SCRAPINGDOG_API_KEY"),
    semaphore_pool=search_pool,
    max_credits_per_day=10000,  # Safety limit
    credits_per_request=5  # Google Search uses 5 credits
)

# Search
results = await client.search("dental software companies", page=1)

# Check credit usage
stats = client.get_credit_stats()
print(f"Credits used: {stats['daily_credits_used']}/{stats['max_credits_per_day']}")
```

## Credit Management for 400 Leads/Day

### Recommended Configuration

```python
client = ScrapingDogClient(
    api_key=api_key,
    semaphore_pool=pool,
    max_credits_per_day=10000,  # Allows 2000 API calls/day
    credits_per_request=5
)
```

### Usage Projection

**First Month (Building Cache):**
- Daily: ~160 API calls (800 credits)
- Monthly: 4,800 calls (24,000 credits)
- Usage: 12% of Lite plan limit ✅

**Subsequent Months (Cache Optimized):**
- Daily: ~40 API calls (200 credits)
- Monthly: 1,200 calls (6,000 credits)
- Usage: 3% of Lite plan limit ✅

### Credit Monitoring

```python
# Check credit status
stats = client.get_credit_stats()

if stats['daily_usage_percent'] > 80:
    print("⚠️ Warning: Approaching daily limit!")
    # Reduce max_pages, increase cache TTL
elif stats['daily_usage_percent'] > 50:
    print("💡 Moderate usage - still safe")
else:
    print("✅ Healthy credit usage")
```

## Optimization Strategies

### 1. Aggressive Caching

```python
# In domain.py, increase cache TTL
DEFAULT_SERP_TTL_HOURS = 72  # 3 days instead of 24 hours
```

### 2. Query Rotation

```python
# Maintain pool of 50+ query variations
# Rotate daily to find unique domains
query_pool = [
    "dental software companies",
    "dental practice management software",
    # ... 48 more variations
]
```

### 3. Domain History

```python
# Use domain history (180-day TTL) to prevent re-searching
# Already built into DomainHistoryManager
```

### 4. Smart Pagination

```python
# Start with 3 pages, increase if needed
max_pages = 3  # Instead of 5
# Only fetch more pages if not enough unique leads found
```

## Error Handling

```python
try:
    results = await client.search(query, page=1)
except ValueError as e:
    # Daily limit reached
    print(f"Daily limit: {e}")
    # Fallback: use cached results, reduce max_pages
except httpx.HTTPStatusError as e:
    if e.response.status_code == 402:
        print("Credits exhausted - upgrade plan")
    elif e.response.status_code == 429:
        print("Rate limit - wait and retry")
```

## Example: Finding 400 Unique Leads

See `src/scrapingdog_example.py` for complete example showing:
- Single query search
- Multi-page search
- Query rotation strategy
- Credit monitoring
- Error handling

## Cost Comparison

| Solution | Monthly Cost | Searches/Month | Cost per 1K Searches |
|----------|--------------|----------------|----------------------|
| ScrapingDog Lite | $40 | 40,000 | $1.00 |
| ScrapingDog Standard | $99 | 200,000 | $0.50 |
| SerpAPI Free | $0 | 100 | N/A |
| SerpAPI Paid | $50+ | 5,000 | $10.00+ |

**Recommendation:** ScrapingDog Lite is the best value for mining operations.

## Support

- ScrapingDog Docs: https://docs.scrapingdog.com/
- Dashboard: https://www.scrapingdog.com/dashboard
- Example Code: `src/scrapingdog_example.py`

