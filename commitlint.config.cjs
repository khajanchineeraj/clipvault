/** Conventional Commits — used by commitlint in the pre-commit hook and the PR workflow. */
module.exports = {
  extends: ["@commitlint/config-conventional"],
  rules: {
    // Keep subjects readable in the GitHub UI
    "header-max-length": [2, "always", 100],
    "body-max-line-length": [2, "always", 200],
  },
};
