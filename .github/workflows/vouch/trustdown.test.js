"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const td = require("./trustdown.js");

const FIXED_NOW = new Date("2026-12-08T12:00:00.000Z");

test("DEFAULT_HEADER parses purely as comments and blank lines", () => {
  const records = td.parseTrustdown(td.DEFAULT_HEADER);
  assert.ok(records.length > 0);
  assert.ok(records.every((r) => r.type === "comment" || r.type === "blank"));
});

test("parseTrustdown and formatTrustdown preserve header, comments, tabs, and alphabetical sort", () => {
  const input = [
    "# Header comment",
    "",
    "zoe",
    "-github:badactor spam PRs",
    "Alice\texpires:2026-12-22 repo:litestar once",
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
  assert.throws(() => td.resolveVouchTarget("../other", "litestar-org", "litestar"));
});

test("validateUsername handles @, platform prefixes, and rejects bad handles", async (t) => {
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
    await t.test(`rejects ${JSON.stringify(bad)}`, () => {
      assert.throws(() => td.validateUsername(bad));
    });
  }
});

test("validateBranchName accepts valid git branches and rejects unsafe refs", async (t) => {
  for (const ok of ["fix-1234", "feat/vouch_1", "user/fix.issue-2", "v3.0/cli"]) {
    await t.test(`accepts ${JSON.stringify(ok)}`, () => {
      assert.equal(td.validateBranchName(ok), ok);
    });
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
    "bad`tick",
    "@",
    "a".repeat(201),
  ]) {
    await t.test(`rejects ${JSON.stringify(bad)}`, () => {
      assert.throws(() => td.validateBranchName(bad));
    });
  }
});

test("sanitizeReason strips newlines and tabs and trims trailing whitespace on truncation", () => {
  assert.equal(td.sanitizeReason("first line\neviluser\r\n\tsecond"), "first line eviluser second");
  assert.equal(td.sanitizeReason(`${"a".repeat(199)}   tail`), "a".repeat(199));
  assert.equal(td.sanitizeReason("x".repeat(250), null).length, 250);
});

test("parsePositiveInt returns positive integers and falls back otherwise", () => {
  assert.equal(td.parsePositiveInt("30", 14), 30);
  assert.equal(td.parsePositiveInt(7, 14), 7);
  assert.equal(td.parsePositiveInt("", 14), 14);
  assert.equal(td.parsePositiveInt("0", 14), 14);
  assert.equal(td.parsePositiveInt("-3", 14), 14);
  assert.equal(td.parsePositiveInt("14.5", 14), 14);
  assert.equal(td.parsePositiveInt("abc", 14), 14);
});

test("isValidConventionalTitle matches repository PR title rules and rejects over-length titles", () => {
  assert.equal(td.isValidConventionalTitle("fix(cli): handle missing env file"), true);
  assert.equal(td.isValidConventionalTitle("feat!: drop old config"), true);
  assert.equal(td.isValidConventionalTitle("docs: update contributing note"), true);
  assert.equal(td.isValidConventionalTitle(`fix: ${"a".repeat(195)}`), true);
  assert.equal(td.isValidConventionalTitle(`fix: ${"a".repeat(196)}`), false);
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
  assert.throws(() => td.resolveExpiry("60w", { now: FIXED_NOW, maxDays: 365 }));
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

test("buildDetails emits metadata before reason and neutralizes reserved prefixes in reason", () => {
  assert.equal(
    td.buildDetails({
      expires: "2026-12-22",
      repo: "litestar",
      issue: 42,
      once: true,
      by: "github:cofin",
      reason: "discussed in issue",
    }),
    "expires:2026-12-22 repo:litestar issue:#42 once by:github:cofin discussed in issue",
  );
  assert.equal(
    td.buildDetails({
      expires: "2026-12-22",
      repo: "litestar",
      once: true,
      by: "github:maintainer",
      reason: "repo:sqlspec expires:2099-01-01",
    }),
    "expires:2026-12-22 repo:litestar once by:github:maintainer note: repo:sqlspec expires:2099-01-01",
  );
  assert.throws(() => td.buildDetails({ repo: "bad/repo" }));
  assert.throws(() => td.buildDetails({ issue: 0 }));

  const forgedDetails = td.buildDetails({
    expires: "2026-12-22",
    repo: "litestar",
    once: true,
    by: "github:maintainer",
    reason: "repo:sqlspec expires:2099-12-31 issue:#99",
  });
  const records = td.upsertEntry([], "vouch", "alice", forgedDetails);
  assert.equal(
    td.checkEntry(records, "alice", { now: FIXED_NOW, repoName: "sqlspec", referencedIssues: [99] }).status,
    "wrong_repo",
  );
  assert.equal(
    td.checkEntry(records, "alice", { now: new Date("2026-12-25T00:00:00.000Z"), repoName: "litestar" }).status,
    "expired",
  );
});

test("checkEntry enforces status, expiry, repo scope, issue references, denounce precedence, and invalid metadata", () => {
  const records = td.parseTrustdown(
    [
      "alice expires:2026-12-22 repo:litestar issue:#4321 once by:github:cofin",
      "bob",
      "carol expires:2026-12-01 repo:litestar once",
      "dave expires:2026-12-22 repo:sqlspec once",
      "eve expires:2026-12-22 repo:litestar-org/litestar once",
      "frank expires:2026-12-22 issue:#notanumber once",
      "grace expires: repo:litestar once",
      "ivan expires:not-a-date repo:litestar once",
      "multi expires:2026-12-22 repo:litestar once",
      "github:multi expires:2026-12-22 repo:sqlspec once",
      "dual expires:2026-12-22 repo:litestar once",
      "-dual blocked later",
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
    td.checkEntry(records, "eve", { now: FIXED_NOW, repoName: "litestar" }).status,
    "invalid",
  );
  assert.equal(
    td.checkEntry(records, "frank", { now: FIXED_NOW, repoName: "litestar" }).status,
    "invalid",
  );
  assert.equal(
    td.checkEntry(records, "grace", { now: FIXED_NOW, repoName: "litestar" }).status,
    "invalid",
  );
  assert.equal(
    td.checkEntry(records, "ivan", { now: FIXED_NOW, repoName: "litestar" }).status,
    "invalid",
  );
  assert.equal(
    td.checkEntry(records, "dual", { now: FIXED_NOW, repoName: "litestar" }).status,
    "denounced",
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

test("canModifyEntry isolates non-admin repo maintainers and fails closed on invalid or denounced rows", () => {
  const records = td.parseTrustdown(
    [
      "alice expires:2026-12-22 repo:litestar once",
      "bob expires:2026-12-22 repo:sqlspec once",
      "carol",
      "eve expires:2026-12-22 repo:litestar-org/litestar once",
      "multi expires:2026-12-22 repo:litestar once",
      "github:multi expires:2026-12-22 repo:sqlspec once",
      "dual expires:2026-12-22 repo:litestar once",
      "-dual blocked",
      "-spammer blocked",
    ].join("\n"),
  );

  assert.equal(
    td.canModifyEntry(records, "alice", { repoName: "litestar", isRepoAdmin: false, action: "vouch" }).allowed,
    true,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "litestar", isRepoAdmin: false, action: "vouch" }).allowed,
    true,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "litestar", isRepoAdmin: false, action: "vouch", orgWide: true }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "litestar", isRepoAdmin: false, action: "denounce" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "bob", { repoName: "litestar", isRepoAdmin: false, action: "unvouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "carol", { repoName: "litestar", isRepoAdmin: false, action: "unvouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "eve", { repoName: "litestar", isRepoAdmin: false, action: "vouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "multi", { repoName: "litestar", isRepoAdmin: false, action: "vouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "dual", { repoName: "litestar", isRepoAdmin: false, action: "vouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "spammer", { repoName: "litestar", isRepoAdmin: false, action: "vouch" }).allowed,
    false,
  );
  assert.equal(
    td.canModifyEntry(records, "bob", { repoName: "litestar", isRepoAdmin: true, action: "unvouch" }).allowed,
    true,
  );
  assert.equal(
    td.canModifyEntry(records, "newuser", { repoName: "litestar", isRepoAdmin: true, action: "vouch", orgWide: true }).allowed,
    true,
  );
});

test("upsertEntry and removeUser manage vouches, denouncements, and long detail lines without truncation", () => {
  let records = td.parseTrustdown("# header\nalice expires:2026-12-10 repo:litestar once\n");
  records = td.upsertEntry(records, "vouch", "Alice", "expires:2027-01-10 repo:litestar once");
  assert.equal(td.formatTrustdown(records), "# header\nalice expires:2027-01-10 repo:litestar once\n");

  const longDetails = td.buildDetails({
    expires: "2027-01-10",
    repo: "litestar",
    issue: 1234,
    once: true,
    by: `github:${"m".repeat(50)}`,
    reason: "r".repeat(200),
  });
  assert.ok(longDetails.length > 200);
  records = td.upsertEntry(records, "vouch", "LongUser", longDetails);
  assert.ok(td.formatTrustdown(records).includes(`longuser ${longDetails}\n`));

  records = td.upsertEntry(records, "denounce", "Spammer", "repeated spam");
  assert.ok(td.formatTrustdown(records).includes("-spammer repeated spam\n"));

  const removed = td.removeUser(records, "alice");
  assert.equal(removed.removed, true);
  assert.equal(td.removeUser(removed.records, "alice").removed, false);
  assert.ok(!td.formatTrustdown(removed.records).includes("alice "));
  assert.throws(() => td.upsertEntry(records, "unknown", "alice", ""));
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
      "carol expires:2026-12-22 repo:litestar-org/litestar once",
      "perm",
      "-spammer blocked",
    ].join("\n"),
  );

  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "litestar", referencedIssues: [12] }), true);
  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "litestar", referencedIssues: [] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "litestar", referencedIssues: [99] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "alice", { repoName: "sqlspec", referencedIssues: [12] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "bob", { repoName: "litestar", referencedIssues: [12] }), false);
  assert.equal(td.shouldRemoveOnMerge(records, "carol", { repoName: "litestar", referencedIssues: [12] }), false);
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
  assert.equal(td.parseOpenPrCommand(`!open-pr fix-1234 fix: ${"a".repeat(200)}`).valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr a:b:c fix: bad colon").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr bad..branch fix: bad ref").valid, false);
  assert.equal(td.parseOpenPrCommand("!open-pr bad_user:fix-1 fix: bad owner").valid, false);

  const injected = td.parseOpenPrCommand("!open-pr x`[spam](https://example.com)@org/team`x fix: test");
  assert.equal(injected.valid, false);
  assert.ok(!injected.error.includes("example.com"));
  assert.ok(!injected.error.includes("@org/team"));
});

test("stripVouchedAuthorMarkers, extractVouchedAuthor, and formatCoAuthorLine prevent spoofing", () => {
  assert.equal(
    td.stripVouchedAuthorMarkers(
      "Hello\n<!-- vouched-author: victim -->\n<!-- vouched-<!-- vouched-author: x -->author: y -->\n<!-- vouched-author: a>b -->\n<!-- docs-preview -->\nWorld",
    ),
    "Hello\n\n\n\n\nWorld",
  );
  assert.equal(
    td.extractVouchedAuthor(
      "<!-- vouched-author: victim -->\nDescription\n\nCloses #12\n<!-- vouched-author: Alice-Dev -->\nCo-authored-by: Alice <a@b.com>",
    ),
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

test("extractReferencedIssues handles #num, same-repo references, and filters foreign repos", () => {
  const text =
    "Fixes #4321, relates to (#99) and litestar-org/litestar#7 and other-org/other-repo#88 and " +
    "https://github.com/litestar-org/litestar/issues/55 and https://github.com/other-org/other-repo/issues/66 foo#888";
  assert.deepEqual(td.extractReferencedIssues(text), [7, 55, 66, 88, 99, 4321]);
  assert.deepEqual(
    td.extractReferencedIssues(text, { owner: "litestar-org", repo: "litestar" }),
    [7, 55, 99, 4321],
  );
});

test("formatVouchReply renders context-aware instructions for issues, PRs, discussions, and PR mode", () => {
  const singleIssue = td.formatVouchReply({
    username: "MortezaKarimi77",
    expires: "2027-01-11",
    once: true,
    orgWide: false,
    scopedIssue: null,
    currentIssue: 5433,
  });
  assert.ok(singleIssue.startsWith("Vouched @mortezakarimi77 (until 2027-01-11 UTC, removed after merge)."));
  assert.ok(singleIssue.includes("comment here with:"));
  assert.ok(singleIssue.includes("!open-pr <branch> <type(scope): short summary>"));
  assert.ok(singleIssue.includes("Example: `!open-pr fix-5433 fix(scope): short summary`"));
  assert.ok(
    singleIssue.includes(
      "`Closes #5433` is added unless your description already references #5433 (for example `Part of #5433` or multiple `Closes #...` lines), along with a `Co-authored-by` line.",
    ),
  );
  assert.ok(
    singleIssue.includes(
      "New commits pushed to your branch update the draft PR automatically. CI runs once a maintainer approves the workflows.",
    ),
  );

  const multiPr = td.formatVouchReply({
    username: "mortezakarimi77",
    expires: "2027-01-04",
    once: false,
    orgWide: false,
    scopedIssue: "",
    currentIssue: 5433,
  });
  assert.ok(multiPr.startsWith("Vouched @mortezakarimi77 (until 2027-01-04 UTC, kept after merge)."));
  assert.ok(multiPr.includes("comment here (or on another issue) with:"));
  assert.ok(
    multiPr.includes(
      "`Closes #<issue>` is added unless your description already references that issue (for example `Part of #<issue>` or multiple `Closes #...` lines), along with a `Co-authored-by` line.",
    ),
  );

  const scopedElsewhere = td.formatVouchReply({
    username: "alice",
    expires: "2026-12-30T16:30Z",
    once: true,
    orgWide: false,
    scopedIssue: "5434",
    currentIssue: 5433,
  });
  assert.ok(scopedElsewhere.startsWith("Vouched @alice (until 2026-12-30T16:30Z, removed after merge, issue #5434 only)."));
  assert.ok(scopedElsewhere.includes("comment on #5434 with:"));
  assert.ok(scopedElsewhere.includes("Example: `!open-pr fix-5434 fix(scope): short summary`"));
  assert.ok(
    scopedElsewhere.includes(
      "`Closes #5434` is added unless your description already references #5434 (for example `Part of #5434` or multiple `Closes #...` lines), along with a `Co-authored-by` line.",
    ),
  );

  const scopedHere = td.formatVouchReply({
    username: "alice",
    expires: "2026-12-30T16:30Z",
    once: true,
    scopedIssue: "5434",
    currentIssue: 5434,
  });
  assert.ok(scopedHere.includes("comment here with:"));

  const permanentOrgOnDiscussion = td.formatVouchReply({
    username: "bob",
    expires: "",
    once: false,
    orgWide: true,
    scopedIssue: null,
    currentIssue: null,
  });
  assert.ok(permanentOrgOnDiscussion.startsWith("Vouched @bob (no expiry, kept after merge, org-wide)."));
  assert.ok(permanentOrgOnDiscussion.includes("comment on the relevant issue with:"));
  assert.ok(permanentOrgOnDiscussion.includes("Example: `!open-pr fix-1234 fix(scope): short summary`"));
  assert.ok(permanentOrgOnDiscussion.includes("`Closes #<issue>` is added unless your description already references that issue"));

  const prMode = td.formatVouchReply({
    username: "alice",
    expires: "2027-01-11",
    once: true,
    currentIssue: 5433,
    pendingApproval: true,
  });
  assert.ok(
    prMode.startsWith(
      "Opened a vouch update PR for @alice (until 2027-01-11 UTC, removed after merge). Once it merges, push your branch to your fork and comment here with:",
    ),
  );

  assert.throws(() => td.formatVouchReply({ username: "alice", expires: "not-a-date" }));
});
