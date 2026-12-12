"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const td = require("./trustdown.js");

const FIXED_NOW = new Date("2026-12-08T12:00:00.000Z");

test("parseTrustdown and formatTrustdown preserve header, comments, and alphabetical sort", () => {
  const input = [
    "# Header comment",
    "",
    "zoe",
    "-github:badactor spam PRs",
    "Alice expires:2026-12-22 repo:litestar once",
    "github:bob",
    "",
  ].join("\n");

  const records = td.parseTrustdown(input);
  const output = td.formatTrustdown(records);

  assert.equal(
    output,
    [
      "# Header comment",
      "",
      "alice expires:2026-12-22 repo:litestar once",
      "-github:badactor spam PRs",
      "github:bob",
      "zoe",
      "",
    ].join("\n"),
  );
});

test("resolveVouchTarget handles empty, bare repo name, owner override, and owner/repo slug", () => {
  assert.deepEqual(td.resolveVouchTarget("", "litestar-org", "litestar"), {
    owner: "litestar-org",
    repo: "litestar",
    sameRepo: true,
  });
  assert.deepEqual(td.resolveVouchTarget("private-list", "litestar-org", "litestar"), {
    owner: "litestar-org",
    repo: "private-list",
    sameRepo: false,
  });
  assert.deepEqual(td.resolveVouchTarget("private-list", "litestar-org", "litestar", "other-org"), {
    owner: "other-org",
    repo: "private-list",
    sameRepo: false,
  });
  assert.deepEqual(td.resolveVouchTarget("litestar-org/private-list", "litestar-org", "litestar"), {
    owner: "litestar-org",
    repo: "private-list",
    sameRepo: false,
  });
  assert.deepEqual(td.resolveVouchTarget("litestar", "litestar-org", "litestar"), {
    owner: "litestar-org",
    repo: "litestar",
    sameRepo: true,
  });
  assert.throws(() => td.resolveVouchTarget("bad/repo/extra", "litestar-org", "litestar"));
  assert.throws(() => td.resolveVouchTarget("bad repo", "litestar-org", "litestar"));
});

test("validateUsername handles @, platform prefixes, and rejects bad handles", () => {
  assert.deepEqual(td.validateUsername("@Alice-Dev"), {
    platform: null,
    username: "alice-dev",
  });
  assert.deepEqual(td.validateUsername("github:Bob-1"), {
    platform: "github",
    username: "bob-1",
  });
  assert.deepEqual(td.validateUsername("a"), { platform: null, username: "a" });

  for (const bad of ["", "-leading", "trailing-", "has space", "line\nbreak", "bad_user", "a".repeat(40)]) {
    assert.throws(() => td.validateUsername(bad));
  }
});

test("validateBranchName accepts valid git branches and rejects unsafe refs", () => {
  for (const ok of ["fix-1234", "feat/vouch_1", "user/fix.issue-2", "v3.0/cli"]) {
    assert.equal(td.validateBranchName(ok), ok);
  }
  for (const bad of [
    "",
    "alice:fix",
    "fix..main",
    "-leading-dash",
    ".hidden",
    "dir/.hidden",
    "branch.lock",
    "dir/name.lock",
    "has space",
    "bad~1",
    "bad^2",
    "bad@{0}",
    "/leading-slash",
    "trailing-slash/",
    "double//slash",
    "@",
    "a".repeat(201),
  ]) {
    assert.throws(() => td.validateBranchName(bad), `Expected rejection for ${JSON.stringify(bad)}`);
  }
});

test("sanitizeReason strips newlines and tabs to block line injection", () => {
  assert.equal(td.sanitizeReason("first line\neviluser\r\n\tsecond"), "first line eviluser second");
  assert.equal(td.sanitizeReason("x".repeat(250)).length, 200);
});

test("isValidConventionalTitle matches repository PR title rules", () => {
  assert.equal(td.isValidConventionalTitle("fix(cli): handle missing env file"), true);
  assert.equal(td.isValidConventionalTitle("feat!: drop old config"), true);
  assert.equal(td.isValidConventionalTitle("docs: update contributing note"), true);
  assert.equal(td.isValidConventionalTitle("Update README"), false);
  assert.equal(td.isValidConventionalTitle("unknown(scope): bad type"), false);
  assert.equal(td.isValidConventionalTitle("fix: "), false);
  assert.equal(td.isValidConventionalTitle(""), false);
});

test("resolveExpiry handles default, hours, days, weeks, exact dates, and limits", () => {
  assert.equal(td.resolveExpiry("", { now: FIXED_NOW, defaultDays: 14, maxDays: 365 }), "2026-12-22");
  assert.equal(td.resolveExpiry("12h", { now: FIXED_NOW }), "2026-12-09T00:00Z");
  assert.equal(td.resolveExpiry("48h", { now: FIXED_NOW }), "2026-12-10T12:00Z");
  assert.equal(td.resolveExpiry("3d", { now: FIXED_NOW }), "2026-12-11");
  assert.equal(td.resolveExpiry("30", { now: FIXED_NOW }), "2027-01-07");
  assert.equal(td.resolveExpiry("2w", { now: FIXED_NOW }), "2026-12-22");
  assert.equal(td.resolveExpiry("until:2027-01-31", { now: FIXED_NOW }), "2027-01-31");
  assert.equal(td.resolveExpiry("2026-12-08", { now: FIXED_NOW }), "2026-12-08");

  assert.throws(() => td.resolveExpiry("0d", { now: FIXED_NOW }));
  assert.throws(() => td.resolveExpiry("400d", { now: FIXED_NOW, maxDays: 365 }));
  assert.throws(() => td.resolveExpiry("200h", { now: FIXED_NOW }));
  assert.throws(() => td.resolveExpiry("2026-12-07", { now: FIXED_NOW }));
  assert.throws(() => td.resolveExpiry("2026-02-30", { now: FIXED_NOW }));
  assert.throws(() => td.resolveExpiry("forever", { now: FIXED_NOW }));
});

test("isExpired checks end-of-day UTC for dates and exact minute for timestamps", () => {
  assert.equal(td.isExpired(null, FIXED_NOW), false);
  assert.equal(td.isExpired("2026-12-08", new Date("2026-12-08T23:59:59.000Z")), false);
  assert.equal(td.isExpired("2026-12-08", new Date("2026-12-09T00:00:00.000Z")), true);
  assert.equal(td.isExpired("2026-12-08T12:00Z", new Date("2026-12-08T12:00:00.000Z")), false);
  assert.equal(td.isExpired("2026-12-08T12:00Z", new Date("2026-12-08T12:00:01.000Z")), true);
  assert.equal(td.isExpired("not-a-date", FIXED_NOW), true);
});

test("checkEntry enforces status, expiry, repo scope, and issue references", () => {
  const records = td.parseTrustdown(
    [
      "alice expires:2026-12-22 repo:litestar issue:#4321 once by:github:cofin",
      "bob",
      "carol expires:2026-12-01 repo:litestar once",
      "dave expires:2026-12-22 repo:sqlspec once",
      "-github:spammer repeated spam",
    ].join("\n"),
  );

  assert.equal(
    td.checkEntry(records, "Alice", { now: FIXED_NOW, repoName: "litestar", referencedIssues: [4321] }).status,
    "vouched",
  );
  assert.equal(
    td.checkEntry(records, "alice", { now: FIXED_NOW, repoName: "litestar", referencedIssues: [9999] }).status,
    "wrong_issue",
  );
  assert.equal(
    td.checkEntry(records, "alice", { now: FIXED_NOW, repoName: "sqlspec", referencedIssues: [4321] }).status,
    "wrong_repo",
  );
  assert.equal(
    td.checkEntry(records, "bob", { now: FIXED_NOW, repoName: "litestar" }).status,
    "vouched",
  );
  assert.equal(
    td.checkEntry(records, "carol", { now: FIXED_NOW, repoName: "litestar" }).status,
    "expired",
  );
  assert.equal(
    td.checkEntry(records, "dave", { now: FIXED_NOW, repoName: "litestar" }).status,
    "wrong_repo",
  );
  assert.equal(
    td.checkEntry(records, "spammer", { now: FIXED_NOW, repoName: "litestar" }).status,
    "denounced",
  );
  assert.equal(
    td.checkEntry(records, "stranger", { now: FIXED_NOW, repoName: "litestar" }).status,
    "unknown",
  );
});

test("canModifyEntry isolates non-admin repo maintainers to their own repo", () => {
  const records = td.parseTrustdown(
    [
      "alice expires:2026-12-22 repo:sqlspec once",
      "bob expires:2026-12-22 repo:litestar once",
      "carol",
      "-spammer blocked",
    ].join("\n"),
  );

  assert.equal(
    td.canModifyEntry(records, "alice", { repoName: "sqlspec", isRepoAdmin: false, action: "vouch" }).allowed,
    true,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "sqlspec", isRepoAdmin: false, action: "vouch" }).allowed,
    true,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "sqlspec", isRepoAdmin: false, action: "vouch", orgWide: true }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "sqlspec", isRepoAdmin: false, action: "denounce" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "bob", { repoName: "sqlspec", isRepoAdmin: false, action: "unvouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "carol", { repoName: "sqlspec", isRepoAdmin: false, action: "unvouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "spammer", { repoName: "sqlspec", isRepoAdmin: false, action: "vouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "bob", { repoName: "sqlspec", isRepoAdmin: true, action: "unvouch" }).allowed,
    true,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "litestar", isRepoAdmin: true, action: "vouch", orgWide: true }).allowed,
    true,
  );
});

test("upsertVouch replaces existing line in place (extend or shorten)", () => {
  let records = td.parseTrustdown("# header\nalice expires:2026-12-10 repo:litestar once\n");
  records = td.upsertVouch(records, "Alice", "expires:2027-01-10 repo:litestar once");
  assert.equal(td.formatTrustdown(records), "# header\nalice expires:2027-01-10 repo:litestar once\n");
});

test("pruneExpired drops only expired vouches and keeps permanent and denounced lines", () => {
  const records = td.parseTrustdown(
    [
      "# header",
      "active expires:2026-12-22 once",
      "-badguy expires:2020-01-01 spam",
      "old-date expires:2026-12-07 once",
      "old-ts expires:2026-12-08T11:59Z once",
      "perm",
    ].join("\n"),
  );

  const { records: next, pruned } = td.pruneExpired(records, FIXED_NOW);
  assert.deepEqual(pruned, ["old-date", "old-ts"]);
  assert.equal(
    td.formatTrustdown(next),
    ["# header", "active expires:2026-12-22 once", "-badguy expires:2020-01-01 spam", "perm", ""].join("\n"),
  );
});

test("shouldRemoveOnMerge removes matching once entries only", () => {
  const records = td.parseTrustdown(
    [
      "alice expires:2026-12-22 repo:litestar issue:#12 once",
      "bob expires:2026-12-22 repo:litestar",
      "perm",
      "-spammer blocked",
    ].join("\n"),
  );

  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "litestar", referencedIssues: [12] }), true);
  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "litestar", referencedIssues: [99] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "sqlspec", referencedIssues: [12] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "bob", { repoName: "litestar", referencedIssues: [12] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "perm", { repoName: "litestar" }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "spammer", { repoName: "litestar" }), false);
});

test("parseCommandComment parses !vouch, !unvouch, !denounce variants and ignores normal comments", () => {
  assert.equal(td.parseCommandComment("Looks good to me"), null);
  assert.equal(td.parseCommandComment("Some note\n!vouch @alice"), null);

  assert.deepEqual(td.parseCommandComment("!vouch"), {
    action: "vouch",
    user: null,
    duration: "",
    issue: null,
    permanent: false,
    keepAfterMerge: false,
    orgWide: false,
    reason: "",
  });

  assert.deepEqual(td.parseCommandComment("!Vouch @alice 48h #1234 talked on discord\nsecond line ignored"), {
    action: "vouch",
    user: "alice",
    duration: "48h",
    issue: 1234,
    permanent: false,
    keepAfterMerge: false,
    orgWide: false,
    reason: "talked on discord",
  });

  assert.deepEqual(td.parseCommandComment("!vouch @bob permanent org keep core helper"), {
    action: "vouch",
    user: "bob",
    duration: "",
    issue: null,
    permanent: true,
    keepAfterMerge: true,
    orgWide: true,
    reason: "core helper",
  });

  assert.deepEqual(td.parseCommandComment("!unvouch @alice"), {
    action: "unvouch",
    user: "alice",
    duration: "",
    issue: null,
    permanent: false,
    keepAfterMerge: false,
    orgWide: false,
    reason: "",
  });

  assert.equal(td.parseCommandComment("!unvouch extra stuff"), null);

  assert.deepEqual(td.parseCommandComment("!denounce @spammer drive-by spam"), {
    action: "denounce",
    user: "spammer",
    duration: "",
    issue: null,
    permanent: false,
    keepAfterMerge: false,
    orgWide: false,
    reason: "drive-by spam",
  });
});

test("parseOpenPrCommand parses branch, optional owner, conventional title, and multiline body", () => {
  assert.equal(td.parseOpenPrCommand("Just a normal issue comment"), null);
  assert.equal(td.parseOpenPrCommand("Note\n!open-pr fix-1 fix: x"), null);

  assert.deepEqual(
    td.parseOpenPrCommand("!open-pr fix-1234 fix(cli): handle missing env file\n\nAdds a check when the file is absent."),
    {
      valid: true,
      owner: null,
      branch: "fix-1234",
      title: "fix(cli): handle missing env file",
      body: "Adds a check when the file is absent.",
    },
  );

  assert.deepEqual(
    td.parseOpenPrCommand("!open-pr Alice:feat/add-flag feat(routing): support custom header"),
    {
      valid: true,
      owner: "alice",
      branch: "feat/add-flag",
      title: "feat(routing): support custom header",
      body: "",
    },
  );

  assert.equal(td.parseOpenPrCommand("!open-pr").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr fix-1234").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr fix-1234 not conventional").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr a:b:c fix: bad colon").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr bad..branch fix: bad ref").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr bad_user:fix-1 fix: bad owner").valid, false);
});

test("extractVouchedAuthor and formatCoAuthorLine parse and sanitize attribution cleanly", () => {
  assert.equal(
    td.extractVouchedAuthor("Description\n\nCloses #12\n<!-- vouched-author: Alice-Dev -->\nCo-authored-by: Alice <a@b.com>"),
    "alice-dev",
  );
  assert.equal(td.extractVouchedAuthor("No marker here"), null);
  assert.equal(td.extractVouchedAuthor("<!-- vouched-author: bad_handle -->"), null);

  assert.equal(
    td.formatCoAuthorLine("Alice\nDev <x>", "alice@example.com"),
    "Co-authored-by: Alice Dev x <alice@example.com>",
  );
  assert.equal(td.formatCoAuthorLine("Alice", "not-an-email"), null);
  assert.equal(td.formatCoAuthorLine("", "alice@example.com"), null);
});

test("extractReferencedIssues handles #num and full GitHub issue URLs", () => {
  const issues = td.extractReferencedIssues(
    "Fixes #4321, relates to (#99) and litestar-org/litestar#7 and https://github.com/litestar-org/litestar/issues/55 foo#888",
  );
  assert.deepEqual(issues, [7, 55, 99, 4321]);
});
