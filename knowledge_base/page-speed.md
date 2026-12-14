# Website Performance Playbook

## Benchmarks

Grade every site on **mobile** first: most local-service searches happen on phones.

| Metric | Good | Needs improvement | Poor |
|---|---|---|---|
| Lighthouse performance score | 90-100 | 50-89 | 0-49 |
| Largest Contentful Paint (LCP) | <= 2.5 s | 2.5-4.0 s | > 4.0 s |
| Interaction to Next Paint (INP, field) | <= 200 ms | 200-500 ms | > 500 ms |
| Total Blocking Time (TBT, lab proxy for INP) | <= 200 ms | 200-600 ms | > 600 ms |
| Cumulative Layout Shift (CLS) | <= 0.1 | 0.1-0.25 | > 0.25 |

Field (real-user) data outranks lab data when PageSpeed Insights returns it.

## Diagnostic rules

- Mobile performance score below 50: **high priority**. Visitors abandon before the offer loads,
  so every downstream funnel fix is wasted until speed is addressed.
- LCP over 4 s: the hero image or headline is the usual culprit; check image weight first.
- TBT over 600 ms: too much JavaScript on the main thread, usually page builders, chat widgets
  and stacked tracking tags.
- CLS over 0.25: images or embeds without dimensions, or late-loading banners pushing content.
- Field data "SLOW" while lab data looks fine: the real audience is on slower devices or
  networks than the lab test; prioritise anyway.

## Recommended fixes

1. Serve hero images as WebP/AVIF, sized to the viewport, with `fetchpriority="high"`.
2. Lazy-load every image below the fold.
3. Defer non-critical JavaScript; load chat widgets and heatmaps after user interaction.
4. Consolidate tracking tags into one Google Tag Manager container.
5. Set explicit width/height on images and embeds to stop layout shift.
6. Put the site behind a CDN with caching; target server response under 0.8 s.
