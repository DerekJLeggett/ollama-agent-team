# Exploratory browser report

- Start URL: http://192.168.1.238:8780/
- Pages visited: 16
- Findings: 4 (2 error, 2 warn)

## Pages

| URL | Status | Title | Load ms | Buttons | Unnamed buttons | Images no alt | Overflow X | Clicks | Page height | Viewport |
|---|---|---|---|---|---|---|---|---|---|---|
| http://192.168.1.238:8780/ | 200 | TheDorey.com | 1437 | 15 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/iptv | 200 | TheDorey.com | 1266 | 23 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/radio | 200 | TheDorey.com | 1346 | 18 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/podcasts | 200 | TheDorey.com | 1367 | 14 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/feeds | 200 | TheDorey.com | 1357 | 13 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/youtube | 200 | TheDorey.com | 1298 | 15 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/gaming | 200 | TheDorey.com | 1356 | 177 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/about | 200 | TheDorey.com | 1281 | 14 | 0 | 0 | False | 0 | 720 | 1280x720 |
| http://192.168.1.238:8780/ | 200 | TheDorey.com | 1500 | 15 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/iptv | 200 | TheDorey.com | 1577 | 23 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/radio | 200 | TheDorey.com | 1272 | 18 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/podcasts | 200 | TheDorey.com | 1272 | 14 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/feeds | 200 | TheDorey.com | 1539 | 13 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/youtube | 200 | TheDorey.com | 1296 | 15 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/gaming | 200 | TheDorey.com | 1322 | 177 | 0 | 0 | False | 0 | 844 | 390x844 |
| http://192.168.1.238:8780/about | 200 | TheDorey.com | 1306 | 14 | 0 | 0 | False | 0 | 844 | 390x844 |

## Findings

- **error** `console-error` http://192.168.1.238:8780/gaming: Failed to load resource: the server responded with a status of 500 (Internal Server Error) (at 1280x720)
- **warn** `failed-request` http://192.168.1.238:8780/gaming: HTTP 500 http://192.168.1.238:8780/__lan/ipc/twitch_top_games (at 1280x720)
- **error** `console-error` http://192.168.1.238:8780/gaming: Failed to load resource: the server responded with a status of 500 (Internal Server Error) (at 390x844)
- **warn** `failed-request` http://192.168.1.238:8780/gaming: HTTP 500 http://192.168.1.238:8780/__lan/ipc/twitch_top_games (at 390x844)

## Recommendations

Based on the test run facts, here are the top recommendations for improving TheDorey.com app:

**1. Problem**: The `/gaming` page consistently returns HTTP 500 errors when fetching `__lan/ipc/twitch_top_games`, causing console errors and preventing game data from loading (found at both 1280x720 and 390x844 resolutions).
**Recommendation**: Implement client-side caching for the Twitch top games endpoint or add a fallback mechanism that displays a "Data Unavailable" message when the server returns a 500 error, rather than failing the entire page load.
**Area**: Reliability

**2. Problem**: The `/gaming` page contains 177 buttons, which is an unusually high density for a single page and likely overwhelms the user interface or causes layout performance issues given the fixed viewport heights observed.
**Recommendation**: Audit the button list on the gaming page to remove duplicates, consolidate related actions into dropdowns, or split the functionality across multiple sub-pages to reduce cognitive load and improve usability.
**Area**: UI

**3. Problem**: The application loads in approximately 1.27s to 1.58s (e.g., 1437ms on home, 1577ms on iptv), which is borderline for a local media dashboard that may be running on less powerful hardware or under network latency.
**Recommendation**: Optimize the JavaScript bundle size and reduce the number of synchronous requests per page to lower the Time to First Byte (TTFB) and improve perceived performance.
**Area**: Performance

**4. Problem**: While no images were found without `alt` text, the high volume of buttons (ranging from 13 to 23 on other pages) suggests a lack of descriptive labels or aria-labels for screen readers, which is critical for an accessible media player.
**Recommendation**: Ensure every button has a unique and descriptive `aria-label` attribute that explains its function to assistive technologies, rather than relying solely on visual text which may be insufficient for complex controls.
**Area**: Accessibility

**5. Problem**: The `/gaming` page shows 177 buttons, while other pages show significantly fewer (e.g., 13–23), indicating a potential inconsistency in how button counts are calculated or displayed across different modules.
**Recommendation**: Investigate the logic used to count buttons on the gaming page to ensure it accurately reflects interactive elements and does not include non-interactive UI components like decorative icons or navigation links.
**Area**: Content
