# HRV-guided training
## Key findings
- Day-to-day HRV-guided prescription (train hard when ln-RMSSD within/above the smallest-worthwhile-change band, easy when below) produces similar or slightly better improvements in VO2max/performance with fewer non-responders and often less high-intensity work (Kiviniemi 2007; Vesterinen 2016; Javaloyes 2019).
- Meta-analyses: small positive effects on submaximal physiological markers; VO2max/performance differences vs predefined plans are small and imprecise (Granero-Gallegos 2020; Medellín Ruiz 2020; review Düking 2021).
- Use **7-day rolling mean of ln-RMSSD** and its CV rather than single-day values; a falling 7d mean with rising CV signals maladaptation, rising mean with low CV typically adaptation (Plews et al. 2012, 2013).
- Wrist/ring-measured overnight HRV is valid for trends, not absolute comparisons across devices.
## Grade: B
## Coaching rules
- **HRV-1** Baseline = 60-day rolling mean ± SD of ln-HRV (personal); SWC = ±0.5 SD.
- **HRV-2** 7d mean below SWC-low → replace intensity with easy/rest; single low day with good feel → proceed easy-moderate, re-check next day.
- **HRV-3** 7d mean below band AND RHR > baseline + 1 SD for ≥3 days → recovery week trigger.
- **HRV-4** Never decide on HRV alone: combine with RHR, sleep, readiness, check-in (stress/soreness/mood) and context (alcohol, illness, travel tags).
- **HRV-5** Abnormally HIGH HRV with high RHR / fatigue can signal parasympathetic saturation in very fit athletes — treat as caution, not green light (Plews 2012).
## Values of the recovery averages
The window, the minimum nights and the width of the own range (HRV-1) that the app computes the
averages of ln-HRV and sleep duration with. The minimums are choices for readability, not research
thresholds.

```toml
[averages]
window_nights = 7
min_nights = 3
baseline_days = 60
baseline_min_nights = 7
band_sd = 0.5
```

## Sources
- Kiviniemi AM et al. Eur J Appl Physiol 2007;101:743–751. doi:10.1007/s00421-007-0552-2
- Vesterinen V et al. Med Sci Sports Exerc 2016;48:1347–1354. doi:10.1249/MSS.0000000000000910
- Javaloyes A et al. IJSPP 2019;14:348–354. doi:10.1123/ijspp.2018-0122
- Plews DJ et al. Eur J Appl Physiol 2012;112:3729–3741. doi:10.1007/s00421-012-2354-4
- Plews DJ et al. Sports Med 2013;43:773–781. doi:10.1007/s40279-013-0071-8
- Granero-Gallegos A et al. Int J Environ Res Public Health 2020;17:7999. doi:10.3390/ijerph17217999
- Düking P et al. J Sci Med Sport 2021;24:1180–1192 (systematic review). doi:10.1016/j.jsams.2021.04.012
- Medellín Ruiz JP et al. Appl Sci 2020;10:8532 (meta-analysis). doi:10.3390/app10238532
