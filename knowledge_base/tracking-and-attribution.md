# Tracking and Attribution Playbook

## Benchmarks

- Google Analytics 4 installed on every page, ideally through Google Tag Manager.
- Key events configured for every conversion: form submit, click-to-call, booking, purchase.
- An ad platform pixel (Meta, LinkedIn, TikTok) for every platform the business advertises on.
- Every owned link that drives traffic (Google Business Profile, email, social bios) carries
  UTM parameters.

## Diagnostic rules

- No analytics detected: **high priority**; the business cannot see which channel produces
  revenue, so no budget decision can be trusted.
- GA4 present but no Tag Manager: **low priority**; every new tag needs a developer.
- Running paid social without that platform's pixel: **high priority**; the ad platform cannot
  optimise for conversions.
- Click-to-call links present but no call tracking: **medium priority**; phone leads are
  invisible in reporting.

## Recommended fixes

1. Install Google Tag Manager, then GA4 through it.
2. Configure GA4 key events for form submits and `tel:` link clicks.
3. Add the pixel of every ad platform in use and enable conversion events.
4. Use dynamic number insertion call tracking so phone leads are attributed to their channel.
5. Review attribution monthly against booked revenue, not just leads.
