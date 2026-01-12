# Lead Submission Format for Validators

## Required JSON Format

When submitting leads to validators, you must use this exact JSON structure:

```json
{
  "business": "SpaceX",                    # REQUIRED - Company name
  "full_name": "Elon Musk",                # REQUIRED - Contact full name
  "first": "Elon",                         # REQUIRED - First name
  "last": "Musk",                          # REQUIRED - Last name
  "email": "elon@spacex.com",              # REQUIRED - Valid business email
  "role": "CEO",                           # REQUIRED - Job title/role
  "website": "https://spacex.com",         # REQUIRED - Company website URL
  "industry": "Science and Engineering",   # REQUIRED - Must match industry_taxonomy.py
  "sub_industry": "Aerospace",             # REQUIRED - Must match industry_taxonomy.py
  "country": "United States",              # REQUIRED - Country name
  "state": "California",                    # REQUIRED for US leads only
  "city": "Hawthorne",                     # REQUIRED for all leads
  "linkedin": "https://linkedin.com/in/elonmusk", # REQUIRED - Person LinkedIn URL
  "company_linkedin": "https://linkedin.com/company/spacex", # REQUIRED - Company LinkedIn URL
  "source_url": "https://spacex.com/careers", # REQUIRED - URL where lead was found
  "description": "Aerospace manufacturer focused on reducing space transportation costs", # REQUIRED - Company description
  "employee_count": "1,001-5,000",         # REQUIRED - Valid ranges below
  
  # Optional but recommended fields:
  "source_type": "company_site",           # Optional - Type of source
  "phone_numbers": ["+1-310-363-6000"],   # Optional - Array of phone numbers
  "founded_year": 2002,                    # Optional - Year company was founded
  "ownership_type": "Private",            # Optional - Private, Public, etc.
  "company_type": "Corporation",          # Optional - Corporation, LLC, etc.
  "number_of_locations": 5,               # Optional - Number of locations
  "socials": {"twitter": "spacex"}        # Optional - Social media links
}
```

## Required Fields Details

### 1. Contact Information (REQUIRED)

- **`business`**: Company name (string)
- **`full_name`**: Contact's full name (string)
- **`first`**: First name (string)
- **`last`**: Last name (string)
- **`email`**: Valid business email (string)
  - Must be valid format: `name@domain.com`
  - Must match name patterns (see Email Requirements below)
  - No generic emails (hello@, info@, support@, etc.)
- **`role`**: Job title/position (string)

### 2. Company Information (REQUIRED)

- **`website`**: Company website URL (string, must be valid URL)
- **`industry`**: Primary industry (string)
  - Must be exact value from `validator_models/industry_taxonomy.py`
  - Examples: "Software", "Science and Engineering", "Financial Services"
- **`sub_industry`**: Sub-industry/niche (string)
  - Must be exact value from `validator_models/industry_taxonomy.py`
  - Must map to valid parent `industry`
  - Examples: "SaaS", "Aerospace", "FinTech"
- **`description`**: Company description (string, max 2048 chars)
- **`employee_count`**: Company size (string)
  - Valid values: `"0-1"`, `"2-10"`, `"11-50"`, `"51-200"`, `"201-500"`, `"501-1,000"`, `"1,001-5,000"`, `"5,001-10,000"`, `"10,001+"`

### 3. Location Information (REQUIRED)

- **`country`**: Country name (string)
  - Use standard names: "United States", "United Kingdom", "Germany", etc.
  - Aliases accepted: "USA", "US", "UK", "UAE", etc.
  - 199 countries supported
- **`city`**: City name (string, REQUIRED for all leads)
- **`state`**: State/Province (string, REQUIRED for US leads only)
  - Required if `country` is "United States", "USA", or "US"
  - Optional for non-US leads

### 4. LinkedIn URLs (REQUIRED)

- **`linkedin`**: Person's LinkedIn profile URL (string)
  - Must be valid LinkedIn URL format
  - Example: `"https://linkedin.com/in/elonmusk"`
- **`company_linkedin`**: Company's LinkedIn page URL (string)
  - Must be valid LinkedIn URL format
  - Example: `"https://linkedin.com/company/spacex"`
  - Used for industry/sub_industry/description verification

### 5. Source Information (REQUIRED)

- **`source_url`**: URL where lead was found (string)
  - Must be actual URL where you found the lead
  - For proprietary databases: set to `"proprietary_database"`
  - LinkedIn URLs are NOT allowed in `source_url`
- **`source_type`**: Type of source (string, optional but recommended)
  - Examples: `"company_site"`, `"public_registry"`, `"proprietary_database"`

## Email Requirements

### Email Validation Rules

1. **Format**: Must be valid `name@domain.com` format
2. **Status**: Only "Valid" emails accepted (catch-all, invalid, unknown rejected)
3. **No Generic Emails**: Rejected if contains:
   - `hello@`, `info@`, `team@`, `support@`, `contact@`, `sales@`, etc.
4. **Name-Email Matching**: Contact's first or last name must appear in email

### Accepted Email Patterns

**Starting with first name:**
- `johndoe@company.com`
- `john.doe@company.com`
- `john_doe@company.com`
- `john-doe@company.com`
- `johnd@company.com`
- `john.d@company.com`
- `jdoe@company.com`
- `j.doe@company.com`

**Starting with last name:**
- `doejohn@company.com`
- `doe.john@company.com`
- `doe_john@company.com`
- `doej@company.com`
- `djohn@company.com`

**Single tokens:**
- `john@company.com`
- `doe@company.com`

## Industry & Sub-Industry

### Finding Valid Values

Check `validator_models/industry_taxonomy.py` for exact values:

```python
INDUSTRY_TAXONOMY = {
    "Aerospace": {
        "industries": ['Science and Engineering'],
        "definition": "..."
    },
    "SaaS": {
        "industries": ['Software'],
        "definition": "..."
    },
    # ... 723 sub-industries total
}
```

**Rules:**
- `sub_industry` must be a key in `INDUSTRY_TAXONOMY`
- `industry` must be in the `industries` list for that `sub_industry`
- Both are case-sensitive

### Example Valid Combinations

```json
{"industry": "Software", "sub_industry": "SaaS"}
{"industry": "Science and Engineering", "sub_industry": "Aerospace"}
{"industry": "Financial Services", "sub_industry": "FinTech"}
```

## Country Format

### US Leads (REQUIRED: country, state, city)
```json
{
  "country": "United States",
  "state": "California",
  "city": "San Francisco"
}
```

### Non-US Leads (REQUIRED: country, city; state optional)
```json
{
  "country": "United Kingdom",
  "city": "London"
}
```

## Complete Example

```json
{
  "business": "Acme Corporation",
  "full_name": "John Smith",
  "first": "John",
  "last": "Smith",
  "email": "john.smith@acme.com",
  "role": "Chief Technology Officer",
  "website": "https://acme.com",
  "industry": "Software",
  "sub_industry": "SaaS",
  "country": "United States",
  "state": "California",
  "city": "San Francisco",
  "linkedin": "https://linkedin.com/in/johnsmith",
  "company_linkedin": "https://linkedin.com/company/acme",
  "source_url": "https://acme.com/about/team",
  "description": "Enterprise SaaS platform for workflow automation",
  "employee_count": "51-200",
  "source_type": "company_site",
  "phone_numbers": ["+1-415-555-1234"],
  "founded_year": 2015,
  "ownership_type": "Private",
  "company_type": "Corporation",
  "number_of_locations": 3,
  "socials": {
    "twitter": "acme",
    "github": "acme"
  }
}
```

## Common Rejection Reasons

| Issue | Fix |
|-------|-----|
| Invalid email format | Verify email follows `name@domain.com` format |
| Email from disposable provider | Use business emails only (no tempmail, etc.) |
| Generic email (hello@, info@) | Use person-specific emails only |
| Name-email mismatch | Email must contain first or last name |
| Invalid industry/sub_industry | Check `industry_taxonomy.py` for exact values |
| Missing state (US leads) | Add `state` field for US leads |
| Invalid employee_count | Use exact values: "0-1", "2-10", etc. |
| Invalid LinkedIn URL | Must be valid LinkedIn profile URL |
| Missing source_url | Provide actual URL where lead was found |

## Data Transformation

Your Lead Sorcerer output (unified_lead_record.json) needs to be transformed to this format. The `sanitize_prospect()` function in `neurons/miner.py` handles this transformation automatically.

## Validation Process

1. **Required Fields Check**: All 15 required fields must be present
2. **Email Validation**: Email must be valid and match name patterns
3. **Industry Validation**: Industry/sub_industry must match taxonomy
4. **Location Validation**: Country/city/state format validated
5. **LinkedIn Validation**: URLs verified and checked for duplicates
6. **Source Validation**: Source URL validated against regulatory requirements

## Notes

- All string fields are automatically HTML-stripped
- URLs are validated for proper format
- Duplicate detection: Email OR (person LinkedIn + company LinkedIn) combination
- Rejected leads can be resubmitted after fixing issues

