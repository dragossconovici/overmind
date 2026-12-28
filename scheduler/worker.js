// Cloudflare Worker "overmind-timer": starts the GitHub Action on time.
// GitHub's own cron silently skips most runs, so this is the primary clock and the
// cron in analyze.yml is the backup. It has no fetch handler: nobody can call it.
//
// Setup (Cloudflare dashboard):
//   - Secret GH_TOKEN: fine-grained token, only the overmind repository, Actions: read and write.
//   - Cron trigger: */15 * * * *
const URL_ =
  "https://api.github.com/repos/dragossconovici/overmind/actions/workflows/analyze.yml/dispatches";

export default {
  async scheduled(event, env) {
    const r = await fetch(URL_, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "overmind-timer",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main", inputs: { auto: "true" } }),
    });
    // Failing loudly marks the run as an error in the Cloudflare dashboard.
    if (!r.ok) throw new Error(`GitHub dispatch failed: HTTP ${r.status}`);
  },
};
