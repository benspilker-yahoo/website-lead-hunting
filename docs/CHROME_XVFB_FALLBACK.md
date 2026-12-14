# Stock Chrome fallback for blocked captures

The direct-URL assessment and shared lead-hunt workflows can use stock Google Chrome under Xvfb after Playwright receives an HTTP 403. The `chrome_xvfb_fallback` workflow input defaults to `true`; set it to `false` to disable this fallback. Other Playwright failures do not trigger Chrome automatically.

The fallback captures desktop (1440×1000) and narrow mobile-width (390×844) screenshots, plus the staged scroll frames, contact sheets, and enlarged bottom details used by the NIM review. These are headed GUI captures from stock Chrome, with no Playwright or WebDriver control.

The candidate is recorded as `captured_screenshots_only`. Its desktop and mobile top/mid views can proceed through the standard three-replicate ChatGPT review. The review reuses those fresh screenshots instead of making another blocked Playwright request. The ordinary candidate-selection path also includes these screenshot-only candidates because their automated priority is deliberately `uncertain`.

The fallback cannot read the page DOM or response status from Chrome, verify exact scroll offsets, check image requests, or test mobile menu interactions. Review prompts and manifests state those limits. NIM reuses the fallback image set when it is needed as a backup scorer; its mobile-navigation audit remains `not_assessed`, and staged scroll positions are not treated as verified page geometry. A fallback capture failure stops that candidate from entering visual review.
