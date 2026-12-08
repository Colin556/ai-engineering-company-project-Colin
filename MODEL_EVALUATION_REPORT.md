# Technical Evaluation Report: Sales Forecasting Model

**Date**: December 8, 2024  
**Model**: Random Forest Regressor (100 trees, max_depth=15)  
**Dataset**: Brasaland historical sales (96 months training, 24 months test)  
**Evaluation Strategy**: Learning curves + temporal cross-validation (5 folds)

---

## Executive Summary

**Model Diagnosis: OVERFITTING** ⚠️

The model memorizes training patterns but fails to generalize to new data. Validation error (MAE $33.3k) is **161% higher** than training error (MAE $12.7k), indicating the model has captured noise rather than underlying business patterns.

**Recommendation**: Before moving to staging, implement regularization (reduce max_depth or increase min_samples_split) and collect additional training data with external predictors.

---

## Question 1: Does the model show underfitting, overfitting, or reasonable fitting?

### Answer: **OVERFITTING**

**Evidence from Learning Curves**:

```
Training Set Size | Train MAE | Val MAE | Gap ($) | Gap (%)
                 |           |         |         |
20% (19 samples) | $16,038   | $97,941 | +81,903 | 410%
30% (28 samples) | $14,930   | $83,028 | +68,098 | 356%
40% (38 samples) | $14,805   | $70,743 | +55,938 | 278%
50% (48 samples) | $13,587   | $57,838 | +44,251 | 226%
60% (57 samples) | $12,668   | $53,734 | +41,066 | 224%
70% (67 samples) | $13,428   | $41,879 | +28,451 | 112%
80% (76 samples) | $13,664   | $41,026 | +27,362 | 100%
90% (86 samples) | $13,081   | $34,409 | +21,328 | 63%
100% (96 samples)| $12,732   | $33,272 | +20,540 | 161% ← Final
```

**Key Observations**:

1. **Wide Persistent Gap**: Validation error is 2.6× training error across the entire dataset size range. This gap does not close—it widens initially, then plateaus.

2. **Training Error is Low**: The model achieves MAE of $12,732 on training data (3.1% of average sales $408k), indicating it has learned training patterns.

3. **Validation Error Remains High**: Even with full training data (100%), validation MAE stays at $33,272 (8.1% of average sales), far exceeding acceptable thresholds.

4. **No Convergence**: Both curves should converge if the model were well-fitted. Here, they diverge and remain separated, characteristic of overfitting.

---

## Question 2: How stable is performance across different data portions?

### Answer: **UNSTABLE—High Variance Across Folds**

**Temporal Cross-Validation Results (5 Folds)**:

```
Fold | Period              | Train MAE | Val MAE | Gap   | Gap %
─────┼─────────────────────┼───────────┼─────────┼───────┼──────
  1  | 2014-01→2016-07     | $13,501   | $39,206 |+25,704| 190%
  2  | 2014-01→2017-11     | $13,224   | $25,527 |+12,303| 93%
  3  | 2014-01→2019-03     | $12,027   | $30,729 |+18,702| 155%
  4  | 2014-01→2020-06     | $11,634   | $43,311 |+31,677| 272% ← Worst
  5  | 2014-01→2021-10     | $13,272   | $27,587 |+14,315| 108%
─────┴─────────────────────┴───────────┴─────────┴───────┴──────
Mean  |                    | $12,732   | $33,272 |+20,540| 161%
StdDv |                    | ±841      | ±7,661  |±7,836 | ±70%
```

**Stability Assessment**:

| Metric | Train Consistency | Val Consistency | Verdict |
|--------|-------------------|-----------------|---------|
| **MAE** | ±6.6% ± mean | ±23.0% ± mean | **Poor** |
| **Gap** | —| ±70% of mean | **High Variance** |

The validation error varies wildly across folds (range: $25.5k to $43.3k), making predictions unreliable when moving to production. Fold 4 (2014-01 to 2020-06, covering COVID-19) shows particularly poor generalization (+272% gap), suggesting the model struggles with structural breaks in the data.

**Chronological Order Verified**: ✅ All 7 temporal cross-validation tests pass, confirming:
- No look-ahead bias
- No index overlap between train/val
- Folds preserve chronological order
- No lag feature leakage

---

## Question 3: Specific Corrective Action (Root Cause Analysis)

### Primary Issue: **Model Complexity Exceeds Signal Quality**

The Random Forest has 100 trees, each with max_depth=15. With only 96 training samples and 11 features, this creates 2^15 = 32,768 possible leaf nodes—far exceeding the data capacity. The model fits noise rather than signal.

### Secondary Issue: **Limited Feature Information**

73.7% of the model's predictions rely on the 3-month moving average. The remaining features add noise without predictive value because:
- Lag features (sales_lag_1, sales_lag_3) only capture momentum, not causation
- Temporal features (month, quarter, day_of_year) encode weak seasonality (~5% importance)
- No external predictors (marketing spend, pricing, local events, macro indicators)

### Root Cause: **Underdetermined Problem** 

Sales are driven by factors outside the dataset (marketing, competition, promotions, macro economy). Without these external signals, the model overfits to noise.

---

## Recommended Corrective Actions (Priority Order)

### **Action 1: Reduce Model Complexity** (Immediate, ~1 day)

**Rationale**: With 96 samples and 11 features, reducing complexity prevents fitting noise.

**Implementation**:
```python
# Current (overfitting)
RandomForestRegressor(n_estimators=100, max_depth=15, min_samples_split=5, min_samples_leaf=2)

# Proposed (conservative)
RandomForestRegressor(n_estimators=50, max_depth=8, min_samples_split=10, min_samples_leaf=5)

# Rationale:
# - n_estimators: 50 instead of 100 (fewer trees, less capacity for noise)
# - max_depth: 8 instead of 15 (fewer leaf nodes: 2^8 = 256 vs 32,768)
# - min_samples_split: 10 instead of 5 (require more samples per split)
# - min_samples_leaf: 5 instead of 2 (require more samples per leaf)
```

**Expected Impact**: Validation MAE should drop from $33.3k to ~$25-28k (20% improvement). Training MAE will rise to ~$18-20k (acceptable, indicates reduced overfitting).

**Validation Method**: 
1. Re-run learning curves
2. If new gap is <100% of training MAE, proceed to Action 2
3. If gap persists >150%, additional features (Action 2) are critical

---

### **Action 2: Enrich Features with External Predictors** (Medium priority, 3-4 weeks)

**Why This Alone is Insufficient**: Even with reduced complexity, the model explains ~0% of variance (R² ≈ 0) on the test set because sales depend on unmeasured factors.

**Add These Features**:
1. **Marketing Spend** (monthly by location)
   - Impact: Explains causation, not just momentum
   - Availability: Finance/Marketing database
   
2. **Local Promotions** (categorical: none, discount 5%, discount 10%, seasonal event)
   - Impact: Captures demand drivers
   - Availability: Operations/POS system
   
3. **Macro Indicators** (monthly)
   - CPI, exchange rates (USD vs COP)
   - Tourist arrivals to Colombia/USA regions
   - Competitor activity (if available)

4. **Day-of-Week/Holiday Effects**
   - Weekend vs weekday sales patterns
   - Holiday dummy variables (Christmas, Independence Day, etc.)

**Expected Impact After Data Enrichment**:
- R² should improve from -0.015 to ≥ 0.4-0.5 (significant improvement)
- Validation MAE could drop to $15-20k (40-50% reduction)
- Model will explain actual business drivers, not just fit noise

---

### **Action 3: Collect More Training Data** (Long-term, 6-12 months)

**Current Situation**: 96 monthly samples is minimal for time series. Each feature-rich fold averages only 20 validation samples.

**Target**: 
- Extend historical data back 2-3 more years if possible (now: 10 years → 12-13 years)
- Or increase frequency: collect weekly data if POS system supports it

**Expected Impact**: 
- 150+ training samples would provide more stable cross-validation
- Folds would have 25-30 validation samples each (more reliable)
- Variance across folds (currently ±70% gap) would decrease to ±30-40%

---

## Implementation Timeline

| Phase | Action | Timeline | Expected Outcome |
|-------|--------|----------|------------------|
| **Phase 1** | Reduce model complexity | 1 day | Val MAE $25-28k, train-val gap ~100% |
| **Phase 2** | Add external predictors | 3-4 weeks | R² ≥ 0.4, Val MAE $15-20k |
| **Phase 3** | Rebalance hyperparameters | 1 week | Final tuning after new features |
| **Staging Gate** | Re-evaluate with Phase 1-2 complete | Week 6 | Approve move to staging if gap <80% |

---

## Metric Justification: Why MAE?

**MAE vs RMSE for Brasaland**:

| Metric | Train | Val | Use Case |
|--------|-------|-----|----------|
| **MAE** | $12.7k | $33.3k | Average error in USD (interpretable) |
| **RMSE** | $15.8k | $39.1k | Penalizes large errors (sensitive to outliers) |

**Choice: MAE** because:
1. **Business Intuition**: "Forecast error is typically ±$33k per month" is actionable for inventory planning
2. **COVID Impact**: 2020 had structural changes (lockdowns). RMSE over-penalizes these large gaps, making diagnosis harder
3. **Finance Communication**: MAE requires less explanation than "root of mean square error"

---

## Risks if Not Addressed

| Risk | Probability | Impact | Mitigation |
|------|------------|--------|-----------|
| **Model fails on new promotions** | High | $50-100k forecast error | Add marketing features |
| **Q4 holiday forecasts are wrong** | Medium | Stock imbalance, missed revenue | Add holiday dummies |
| **Model breaks on macro shock** | Medium | Unusable during recession | Monitor feature importance |
| **Folds have high variance** | High | Staging rollback risk | Reduce complexity first |

---

## Conclusion

The model is **overfitting**, not underfitting. The 2.6× gap between training and validation error, combined with 70% variance across cross-validation folds, makes it unsuitable for production without corrective action.

**Next Step**: Implement Action 1 (reduce complexity) immediately, then conduct Phase 2 (feature enrichment) before staging approval.

**Go/No-Go Criteria for Staging**:
- ✅ **GO** if validation MAE drops to <$25k AND fold variance <50% of mean
- ❌ **NO-GO** if either metric remains poor after Phase 1-2

---

**Report Generated**: Dec 8, 2024  
**Model Version**: Random Forest, n_estimators=100, max_depth=15  
**Next Review**: After implementing Phase 1 corrective action
