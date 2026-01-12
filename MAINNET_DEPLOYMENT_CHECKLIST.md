# 🚀 Mainnet Deployment Readiness Checklist

**Assessment Date:** 2025-01-XX  
**Current Status:** ⚠️ **NOT READY** - Critical issues need fixing

---

## ✅ **COMPLETED ITEMS**

### 1. API Configuration ✅
- ✅ **Groq API**: Configured with real key (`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`)
- ✅ **ScrapingDog API**: 4 keys configured with multi-key rotation
  - Key 1: `695fe5f5b8b0ff3844c41e4a`
  - Key 2: `695fe653dc79c3c522c6466d`
  - Key 3: `695fe67625d55b7abb260b5f`
  - Key 4: `695fe68e28902174e16874a1`
- ✅ **Selenium**: Configured (headless Chrome)
- ✅ **Multi-Key Rotation**: Implemented and enabled

### 2. Core Features ✅
- ✅ Daily submission limit (400 leads/day) implemented
- ✅ Automatic daily reset at midnight UTC
- ✅ API call prevention when limit reached
- ✅ Required field mapping (all 15 fields mapped)
- ✅ Multi-key ScrapingDog client created
- ✅ Rate limiting and retry logic implemented

### 3. Code Quality ✅
- ✅ Error handling implemented
- ✅ Retry logic with exponential backoff
- ✅ Credit tracking per key
- ✅ Proper async/await patterns

---

## ❌ **CRITICAL ISSUES - MUST FIX BEFORE MAINNET**

### 1. **Network Configuration** 🔴 **CRITICAL**
**Current:** `SUBTENSOR_NETWORK=test`  
**Required:** `SUBTENSOR_NETWORK=finney`

**Impact:**
- Currently on testnet, won't earn real TAO rewards
- Need to switch to mainnet before deployment

**Fix:**
```bash
# Update .env file
SUBTENSOR_NETWORK=finney
```

**Status:** ❌ **NOT FIXED**

---

### 2. **Missing Pre-Submission Validation** 🔴 **CRITICAL**
**Problem:**
- Current code only checks `email` and `business` fields
- Missing validation for all 15 required fields before submission
- Leads with missing fields will be submitted and rejected by gateway
- Wastes daily submission slots (400/day limit)
- Counts against rejection limit (100 rejections/day)

**Current Code (line 509):**
```python
# Only checks email and business
if legacy_lead.get("email") and legacy_lead.get("business"):
    legacy_leads.append(legacy_lead)
```

**Required Fields (15 total):**
1. `business` ✅ (checked)
2. `full_name` ❌ (not checked)
3. `first` ❌ (not checked)
4. `last` ❌ (not checked)
5. `email` ✅ (checked)
6. `role` ❌ (not checked)
7. `website` ❌ (not checked)
8. `industry` ❌ (not checked)
9. `sub_industry` ❌ (not checked)
10. `country` ❌ (not checked)
11. `city` ❌ (not checked)
12. `state` ❌ (not checked for US leads)
13. `linkedin` ❌ (not checked)
14. `company_linkedin` ❌ (not checked)
15. `source_url` ❌ (not checked)
16. `description` ❌ (not checked)
17. `employee_count` ❌ (not checked)

**Impact:**
- High rejection rate (gateway will reject incomplete leads)
- Wasted API calls (ScrapingDog, Groq, Selenium)
- Wasted submission slots
- Potential rate limit issues

**Fix Required:**
Add comprehensive validation function:
```python
def is_complete_lead(lead: dict) -> bool:
    """Check if lead has all required fields."""
    REQUIRED_FIELDS = [
        "business", "full_name", "first", "last", "email", "role",
        "website", "industry", "sub_industry", "country", "city",
        "linkedin", "company_linkedin", "source_url", "description", "employee_count"
    ]
    
    for field in REQUIRED_FIELDS:
        value = lead.get(field)
        if not value or (isinstance(value, str) and not value.strip()):
            return False
    
    # Special check: state required for US leads
    country = lead.get("country", "").lower()
    if "united states" in country or "usa" in country or country == "us":
        if not lead.get("state"):
            return False
    
    return True
```

**Status:** ❌ **NOT FIXED**

---

### 3. **API Capacity Concerns** 🟡 **IMPORTANT**
**Current Capacity:**
- ScrapingDog: 4 free keys = 4,000 credits/month = ~26 searches/day
- Groq: 14,400 requests/day ✅ (sufficient)
- Selenium: Unlimited ✅ (sufficient)

**For 400 Leads/Day:**
- Need: ~200 searches/day
- Have: ~26 searches/day
- Gap: **~8x insufficient**

**Impact:**
- May not be able to generate 400 leads/day consistently
- Keys will exhaust quickly
- Need to optimize or upgrade

**Recommendations:**
1. Optimize search queries to get more leads per search
2. Consider upgrading 1-2 ScrapingDog keys to paid tier
3. Monitor usage and adjust strategy

**Status:** ⚠️ **NEEDS MONITORING**

---

## 🟡 **IMPORTANT ITEMS - RECOMMENDED FIXES**

### 4. **Error Logging & Monitoring** 🟡
**Current:** Basic logging implemented  
**Recommended:** Enhanced monitoring for:
- API usage per key
- Lead quality metrics
- Approval/rejection rates
- Credit consumption patterns

**Status:** ⚠️ **BASIC IMPLEMENTATION**

### 5. **Testing** 🟡
**Recommended:**
- Test on testnet first
- Verify all 4 ScrapingDog keys work
- Test multi-key rotation
- Verify lead quality
- Test daily limit enforcement

**Status:** ⚠️ **NOT TESTED**

---

## 📊 **MAINNET READINESS SCORE**

### **Current Score: 60/100** ⚠️

**Breakdown:**
- ✅ API Configuration: 20/20
- ✅ Core Features: 15/15
- ✅ Code Quality: 10/10
- ❌ Network Config: 0/10 (on testnet)
- ❌ Pre-Submission Validation: 0/20 (missing)
- ⚠️ API Capacity: 10/15 (may be insufficient)
- ⚠️ Testing: 5/10 (not tested)

**Target Score: 85/100** for safe mainnet deployment

---

## 🎯 **ACTION PLAN**

### **Phase 1: Critical Fixes (Before Mainnet)** 🔴
1. ✅ Switch to mainnet (`SUBTENSOR_NETWORK=finney`)
2. ✅ Add pre-submission validation for all 15 required fields
3. ✅ Filter incomplete leads before submission
4. ✅ Test validation logic

**Estimated Time:** 1-2 hours

### **Phase 2: Testing (Before Mainnet)** 🟡
1. ✅ Test on testnet with real API keys
2. ✅ Verify multi-key rotation works
3. ✅ Verify daily limit enforcement
4. ✅ Monitor lead quality and approval rates
5. ✅ Test error handling and retry logic

**Estimated Time:** 2-4 hours

### **Phase 3: Optimization (After Mainnet)** 🟢
1. Monitor API usage and capacity
2. Optimize search queries for better lead yield
3. Consider upgrading ScrapingDog keys if needed
4. Fine-tune ICP matching for higher rep_scores

**Estimated Time:** Ongoing

---

## ✅ **DEPLOYMENT STEPS**

### **Step 1: Fix Critical Issues**
```bash
# 1. Update network to mainnet
sed -i 's/SUBTENSOR_NETWORK=test/SUBTENSOR_NETWORK=finney/' .env

# 2. Add pre-submission validation (code changes needed)
# See fix above for is_complete_lead() function
```

### **Step 2: Test on Testnet First**
```bash
# Keep SUBTENSOR_NETWORK=test for initial testing
# Run miner and verify:
# - All 4 ScrapingDog keys work
# - Multi-key rotation works
# - Daily limit enforced
# - Leads have all required fields
```

### **Step 3: Switch to Mainnet**
```bash
# After successful testnet testing:
# 1. Update SUBTENSOR_NETWORK=finney
# 2. Verify wallet has TAO for registration
# 3. Register on subnet 71
# 4. Start miner
```

---

## 🚨 **RISK ASSESSMENT**

### **High Risk** 🔴
- **Missing Validation**: Will cause high rejection rate, wasted slots
- **Testnet Config**: Won't earn rewards on mainnet

### **Medium Risk** 🟡
- **API Capacity**: May not sustain 400 leads/day consistently
- **Untested**: No real-world testing with actual API keys

### **Low Risk** 🟢
- **Code Quality**: Good error handling and retry logic
- **API Keys**: All configured correctly

---

## 📝 **FINAL VERDICT**

### **Current Status: ❌ NOT READY FOR MAINNET**

**Critical Blockers:**
1. ❌ Still on testnet (need to switch to mainnet)
2. ❌ Missing pre-submission validation (will cause high rejections)

**After Fixes: ✅ READY FOR MAINNET**

**Estimated Time to Ready:** 2-4 hours (fixes + testing)

---

## 🔧 **QUICK FIX GUIDE**

### **1. Switch to Mainnet**
```bash
# Edit .env file
SUBTENSOR_NETWORK=finney
```

### **2. Add Pre-Submission Validation**
Add this function to `main_leads.py`:
```python
def is_complete_lead(lead: dict) -> bool:
    """Check if lead has all required fields for validator submission."""
    REQUIRED_FIELDS = [
        "business", "full_name", "first", "last", "email", "role",
        "website", "industry", "sub_industry", "country", "city",
        "linkedin", "company_linkedin", "source_url", "description", "employee_count"
    ]
    
    # Check all required fields
    for field in REQUIRED_FIELDS:
        value = lead.get(field)
        if not value or (isinstance(value, str) and not value.strip()):
            return False
    
    # Special check: state required for US leads
    country = lead.get("country", "").lower().strip()
    us_aliases = ["united states", "usa", "us", "u.s.", "u.s.a.", "america"]
    if country in us_aliases:
        if not lead.get("state") or not lead.get("state").strip():
            return False
    
    return True
```

Then update line 509:
```python
# Replace this:
if legacy_lead.get("email") and legacy_lead.get("business"):
    legacy_leads.append(legacy_lead)

# With this:
if is_complete_lead(legacy_lead):
    legacy_leads.append(legacy_lead)
else:
    print(f"⚠️ Skipping incomplete lead: missing required fields")
```

---

**Last Updated:** 2025-01-XX  
**Next Review:** After fixes implemented




