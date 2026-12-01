/** Conventional Commits — used by commitlint in ci_local and the PR workflow. */
module.exports = {
  extends: ["@commitlint/config-conventional"],
  rules: {
    // Keep subjects readable in the GitHub UI
    "header-max-length": [2, "always", 100],
    "body-max-line-length": [2, "always", 200],
  },
};
