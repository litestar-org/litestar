"use strict";

/**
 * Trustdown (VOUCHED.td) parser, formatter, and command helper.
 *
 * Compatible with https://github.com/mitchellh/vouch flat-file syntax:
 *   - Comments start with `#`
 *   - Optional platform prefix: `github:username`
 *   - Denouncements start with `-`
 *   - Optional trailing details separated by the first space
 *
 * Temporary workflow helper intended for removal once GitHub adds built-in
 * pull request access for vetted external contributors without write access.
 */

const DEFAULT_HEADER = [
  "# Vouched contributors list (Trustdown format).",
  "#",
  "# Compatible with https://github.com/mitchellh/vouch.",
  "# Optional tokens after the username:",
  "#   expires:YYYY-MM-DD         UTC expiry date (inclusive through 23:59:59Z)",
  "#   expires:YYYY-MM-DDTHH:MMZ  Exact UTC expiry timestamp (for hour windows)",
  "#   repo:<name>                Limit vouch to one repository (omit for org-wide)",
  "#   issue:#1234                Limit !open-pr to issue #1234",
  "#   once                       Remove entry automatically when the PR merges",
  "#   by:<actor>                 Who added the entry (e.g. github:cofin)",
  "",
].join("\n");

const GITHUB_USERNAME_RE = /^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?$/;
const PLATFORM_RE = /^[a-z0-9_-]{1,32}$/;
const REPO_NAME_RE = /^[a-zA-Z0-9._-]+$/;
const REPO_SLUG_RE = /^[a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+$/;
const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const TIMESTAMP_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})Z$/;
const VOUCHED_AUTHOR_RE = /<!--\s*vouched-author:\s*([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?)\s*-->/i;
const CONVENTIONAL_TYPES = [
  "build",
  "chore",
  "ci",
  "docs",
  "feat",
  "fix",
  "perf",
  "refactor",
  "revert",
  "style",
  "test",
];
const CONVENTIONAL_TITLE_RE = new RegExp(`^(${CONVENTIONAL_TYPES.join("|")})(\\([^)]+\\))?!?: .+`);
const MAX_HOURS = 168;
const MAX_REASON_LENGTH = 200;
const MAX_BRANCH_LENGTH = 200;
const MAX_TITLE_LENGTH = 200;
const MAX_PR_BODY_LENGTH = 16000;

function splitRepoSlug(slug) {
  const trimmed = String(slug || "").trim();
  if (!REPO_SLUG_RE.test(trimmed)) {
    throw new Error(`Invalid repository slug: ${JSON.stringify(slug)}`);
  }
  const [owner, repo] = trimmed.split("/");
  return { owner, repo };
}

function resolveVouchTarget(rawRepo, defaultOwner, defaultRepo, rawOwner = "") {
  const repoInput = String(rawRepo || "").trim();
  const ownerOverride = String(rawOwner || "").trim();

  let owner;
  let repo;
  if (!repoInput) {
    owner = String(defaultOwner || "").trim();
    repo = String(defaultRepo || "").trim();
  } else if (repoInput.includes("/")) {
    const parsed = splitRepoSlug(repoInput);
    owner = parsed.owner;
    repo = parsed.repo;
  } else {
    owner = ownerOverride || String(defaultOwner || "").trim();
    repo = repoInput;
  }

  if (!REPO_NAME_RE.test(owner) || !REPO_NAME_RE.test(repo)) {
    throw new Error("Invalid vouch list repository configuration.");
  }

  const sameRepo =
    owner.toLowerCase() === String(defaultOwner || "").trim().toLowerCase() &&
    repo.toLowerCase() === String(defaultRepo || "").trim().toLowerCase();

  return { owner, repo, sameRepo };
}

function validateUsername(raw) {
  let value = String(raw || "").trim();
  if (value.startsWith("@")) {
    value = value.slice(1);
  }
  if (!value) {
    throw new Error("Username is required.");
  }

  let platform = null;
  let username = value;
  const colonIdx = value.indexOf(":");
  if (colonIdx !== -1) {
    platform = value.slice(0, colonIdx).toLowerCase();
    username = value.slice(colonIdx + 1);
    if (!PLATFORM_RE.test(platform)) {
      throw new Error(`Invalid platform prefix: ${JSON.stringify(platform)}`);
    }
  }

  if (!GITHUB_USERNAME_RE.test(username)) {
    throw new Error(`Invalid GitHub username: ${JSON.stringify(raw)}`);
  }

  return { platform, username: username.toLowerCase() };
}

function validateBranchName(raw) {
  const branch = String(raw || "").trim();
  if (!branch || branch.length > MAX_BRANCH_LENGTH) {
    throw new Error("Branch name is required and must be 200 characters or fewer.");
  }
  if (
    /[\x00-\x20\x7f~^:?*[\\]/.test(branch) ||
    branch.includes("..") ||
    branch.includes("@{") ||
    branch.includes("//") ||
    branch.startsWith("/") ||
    branch.endsWith("/") ||
    branch.startsWith("-") ||
    branch.startsWith(".") ||
    branch.endsWith(".") ||
    branch === "@"
  ) {
    throw new Error(`Invalid branch name: ${JSON.stringify(raw)}`);
  }
  for (const part of branch.split("/")) {
    if (!part || part.startsWith(".") || part.endsWith(".lock")) {
      throw new Error(`Invalid branch name: ${JSON.stringify(raw)}`);
    }
  }
  return branch;
}

function sanitizeReason(raw, maxLength = MAX_REASON_LENGTH) {
  if (raw == null) {
    return "";
  }
  const cleaned = String(raw)
    .replace(/[\r\n\t]+/g, " ")
    .replace(/ {2,}/g, " ")
    .trim();
  if (cleaned.length <= maxLength) {
    return cleaned;
  }
  return cleaned.slice(0, maxLength).trimEnd();
}

function isValidConventionalTitle(raw) {
  const title = sanitizeReason(raw, MAX_TITLE_LENGTH);
  if (!title || title.length > MAX_TITLE_LENGTH) {
    return false;
  }
  return CONVENTIONAL_TITLE_RE.test(title);
}

function parseHandleLenient(raw) {
  const lower = String(raw || "").trim().toLowerCase();
  const colonIdx = lower.indexOf(":");
  if (colonIdx !== -1) {
    return {
      platform: lower.slice(0, colonIdx) || null,
      username: lower.slice(colonIdx + 1),
    };
  }
  return { platform: null, username: lower };
}

function parseLine(line) {
  const trimmed = line.trim();
  if (!trimmed) {
    return { type: "blank", platform: null, username: null, details: null };
  }
  if (trimmed.startsWith("#")) {
    return { type: "comment", platform: null, username: null, details: line };
  }

  const isDenounce = trimmed.startsWith("-");
  const rest = isDenounce ? trimmed.slice(1) : trimmed;
  const spaceIdx = rest.indexOf(" ");
  const handlePart = spaceIdx === -1 ? rest : rest.slice(0, spaceIdx);
  const detailsPart = spaceIdx === -1 ? null : rest.slice(spaceIdx + 1).trim() || null;
  const { platform, username } = parseHandleLenient(handlePart);

  return {
    type: isDenounce ? "denounce" : "vouch",
    platform,
    username,
    details: detailsPart,
  };
}

function parseTrustdown(text) {
  const normalized = String(text || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  if (!normalized) {
    return [];
  }
  const lines = normalized.endsWith("\n")
    ? normalized.slice(0, -1).split("\n")
    : normalized.split("\n");
  return lines.map(parseLine);
}

function sortRecords(records) {
  const header = records.filter((r) => r.type !== "vouch" && r.type !== "denounce");
  const entries = records
    .filter((r) => r.type === "vouch" || r.type === "denounce")
    .slice()
    .sort((a, b) => a.username.localeCompare(b.username, "en", { sensitivity: "base" }));
  return [...header, ...entries];
}

function formatLine(record) {
  if (record.type === "blank") {
    return "";
  }
  if (record.type === "comment") {
    return record.details || "#";
  }
  const prefix = record.type === "denounce" ? "-" : "";
  const handle = record.platform ? `${record.platform}:${record.username}` : record.username;
  const details = sanitizeReason(record.details);
  return details ? `${prefix}${handle} ${details}` : `${prefix}${handle}`;
}

function formatTrustdown(records) {
  const sorted = sortRecords(records);
  if (sorted.length === 0) {
    return "";
  }
  return `${sorted.map(formatLine).join("\n")}\n`;
}

function parseDetails(details) {
  const result = {
    expires: null,
    repo: null,
    issue: null,
    once: false,
    by: null,
    reason: "",
  };
  if (!details) {
    return result;
  }

  const freeTokens = [];
  for (const token of String(details).trim().split(/\s+/)) {
    if (!token) {
      continue;
    }
    const lower = token.toLowerCase();
    if (lower.startsWith("expires:")) {
      result.expires = token.slice("expires:".length);
    } else if (lower.startsWith("repo:")) {
      const repoVal = token.slice("repo:".length);
      if (REPO_NAME_RE.test(repoVal)) {
        result.repo = repoVal;
      } else {
        freeTokens.push(token);
      }
    } else if (lower.startsWith("issue:")) {
      const issueMatch = token.slice("issue:".length).match(/^#?(\d+)$/);
      if (issueMatch && Number(issueMatch[1]) > 0) {
        result.issue = Number(issueMatch[1]);
      } else {
        freeTokens.push(token);
      }
    } else if (lower === "once") {
      result.once = true;
    } else if (lower.startsWith("by:")) {
      result.by = token.slice("by:".length);
    } else {
      freeTokens.push(token);
    }
  }
  result.reason = freeTokens.join(" ");
  return result;
}

function buildDetails({ expires, repo, issue, once, by, reason } = {}) {
  const tokens = [];
  if (expires) {
    tokens.push(`expires:${expires}`);
  }
  if (repo) {
    const cleanRepo = String(repo).trim();
    if (!REPO_NAME_RE.test(cleanRepo)) {
      throw new Error(`Invalid repo name: ${JSON.stringify(repo)}`);
    }
    tokens.push(`repo:${cleanRepo}`);
  }
  if (issue != null && issue !== "") {
    const issueNum = Number(String(issue).replace(/^#/, ""));
    if (!Number.isInteger(issueNum) || issueNum <= 0) {
      throw new Error(`Invalid issue number: ${JSON.stringify(issue)}`);
    }
    tokens.push(`issue:#${issueNum}`);
  }
  if (once) {
    tokens.push("once");
  }
  if (by) {
    const cleanBy = sanitizeReason(by, 64).replace(/\s+/g, "_");
    if (cleanBy) {
      tokens.push(`by:${cleanBy}`);
    }
  }
  const cleanReason = sanitizeReason(reason);
  if (cleanReason) {
    tokens.push(cleanReason);
  }
  return tokens.join(" ");
}

function isValidCalendarDate(year, month, day) {
  const dt = new Date(Date.UTC(year, month - 1, day));
  return (
    dt.getUTCFullYear() === year &&
    dt.getUTCMonth() === month - 1 &&
    dt.getUTCDate() === day
  );
}

function formatUtcDate(date) {
  const y = String(date.getUTCFullYear()).padStart(4, "0");
  const m = String(date.getUTCMonth() + 1).padStart(2, "0");
  const d = String(date.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function formatUtcTimestamp(date) {
  const hh = String(date.getUTCHours()).padStart(2, "0");
  const mm = String(date.getUTCMinutes()).padStart(2, "0");
  return `${formatUtcDate(date)}T${hh}:${mm}Z`;
}

function parsePositiveInt(raw, fallback) {
  if (raw == null || String(raw).trim() === "") {
    return fallback;
  }
  const value = Number(String(raw).trim());
  if (!Number.isInteger(value) || value <= 0) {
    return fallback;
  }
  return value;
}

function resolveExpiry(durationInput, { now = new Date(), defaultDays = 14, maxDays = 365 } = {}) {
  const safeMax = parsePositiveInt(maxDays, 365);
  const safeDefault = Math.min(parsePositiveInt(defaultDays, 14), safeMax);
  const raw = String(durationInput == null ? "" : durationInput).trim();

  if (!raw) {
    const target = new Date(now.getTime() + safeDefault * 86400_000);
    return formatUtcDate(target);
  }

  const normalized = raw.replace(/^(?:until|days|duration)[:=]/i, "").trim();

  const hoursMatch = normalized.match(/^(\d+)h$/i);
  if (hoursMatch) {
    const hours = Number(hoursMatch[1]);
    const hourCap = Math.min(MAX_HOURS, safeMax * 24);
    if (!Number.isInteger(hours) || hours < 1 || hours > hourCap) {
      throw new Error(`Hour duration must be between 1h and ${hourCap}h (got ${raw}).`);
    }
    const target = new Date(now.getTime() + hours * 3600_000);
    return formatUtcTimestamp(target);
  }

  const weeksMatch = normalized.match(/^(\d+)w$/i);
  if (weeksMatch) {
    const weeks = Number(weeksMatch[1]);
    const days = weeks * 7;
    if (!Number.isInteger(weeks) || weeks < 1 || days > safeMax) {
      throw new Error(`Duration exceeds maximum of ${safeMax} days (got ${raw}).`);
    }
    const target = new Date(now.getTime() + days * 86400_000);
    return formatUtcDate(target);
  }

  const daysMatch = normalized.match(/^(\d+)d?$/i);
  if (daysMatch) {
    const days = Number(daysMatch[1]);
    if (!Number.isInteger(days) || days < 1 || days > safeMax) {
      throw new Error(`Day duration must be between 1 and ${safeMax} (got ${raw}).`);
    }
    const target = new Date(now.getTime() + days * 86400_000);
    return formatUtcDate(target);
  }

  const dateMatch = normalized.match(DATE_RE);
  if (dateMatch) {
    const year = Number(dateMatch[1]);
    const month = Number(dateMatch[2]);
    const day = Number(dateMatch[3]);
    if (!isValidCalendarDate(year, month, day)) {
      throw new Error(`Invalid calendar date: ${JSON.stringify(raw)}`);
    }
    const todayStr = formatUtcDate(now);
    const maxDateStr = formatUtcDate(new Date(now.getTime() + safeMax * 86400_000));
    if (normalized < todayStr) {
      throw new Error(`Expiry date ${normalized} is in the past (today UTC is ${todayStr}).`);
    }
    if (normalized > maxDateStr) {
      throw new Error(`Expiry date ${normalized} exceeds max window (${maxDateStr}).`);
    }
    return normalized;
  }

  throw new Error(
    `Invalid duration ${JSON.stringify(raw)}. Use e.g. 12h, 3d, 2w, 30, or YYYY-MM-DD.`,
  );
}

function isExpired(expires, now = new Date()) {
  if (!expires) {
    return false;
  }
  const dateMatch = expires.match(DATE_RE);
  if (dateMatch) {
    const year = Number(dateMatch[1]);
    const month = Number(dateMatch[2]);
    const day = Number(dateMatch[3]);
    if (!isValidCalendarDate(year, month, day)) {
      return true;
    }
    const endOfDay = Date.UTC(year, month - 1, day, 23, 59, 59, 999);
    return now.getTime() > endOfDay;
  }

  const tsMatch = expires.match(TIMESTAMP_RE);
  if (tsMatch) {
    const year = Number(tsMatch[1]);
    const month = Number(tsMatch[2]);
    const day = Number(tsMatch[3]);
    const hour = Number(tsMatch[4]);
    const minute = Number(tsMatch[5]);
    if (!isValidCalendarDate(year, month, day) || hour > 23 || minute > 59) {
      return true;
    }
    const cutoff = Date.UTC(year, month - 1, day, hour, minute, 0, 0);
    return now.getTime() > cutoff;
  }

  return true;
}

function handleMatches(record, targetHandle, defaultPlatform) {
  if (record.type !== "vouch" && record.type !== "denounce") {
    return false;
  }
  const def = defaultPlatform ? defaultPlatform.toLowerCase() : null;
  const entryPlatform = record.platform ? record.platform.toLowerCase() : def;
  const checkPlatform = targetHandle.platform ? targetHandle.platform.toLowerCase() : def;
  const platformMatches =
    checkPlatform === null || entryPlatform === null || entryPlatform === checkPlatform;
  return record.username.toLowerCase() === targetHandle.username && platformMatches;
}

function findEntry(records, username, { defaultPlatform = "github" } = {}) {
  const handle = validateUsername(username);
  for (const record of records) {
    if (handleMatches(record, handle, defaultPlatform)) {
      return record;
    }
  }
  return null;
}

function extractReferencedIssues(text) {
  const found = new Set();
  const source = String(text || "");
  for (const match of source.matchAll(/(?:^|[\s([,])#(\d+)\b/g)) {
    const num = Number(match[1]);
    if (num > 0) {
      found.add(num);
    }
  }
  for (const match of source.matchAll(/(?:^|[\s([,])[a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+#(\d+)\b/g)) {
    const num = Number(match[1]);
    if (num > 0) {
      found.add(num);
    }
  }
  for (const match of source.matchAll(/https:\/\/github\.com\/[^\s/]+\/[^\s/]+\/issues\/(\d+)\b/g)) {
    const num = Number(match[1]);
    if (num > 0) {
      found.add(num);
    }
  }
  return Array.from(found).sort((a, b) => a - b);
}

function checkEntry(
  records,
  username,
  { now = new Date(), repoName = "", referencedIssues = [], defaultPlatform = "github" } = {},
) {
  const entry = findEntry(records, username, { defaultPlatform });
  if (!entry) {
    return { status: "unknown", entry: null, details: null };
  }
  const details = parseDetails(entry.details);
  if (entry.type === "denounce") {
    return { status: "denounced", entry, details };
  }
  if (details.expires && isExpired(details.expires, now)) {
    return { status: "expired", entry, details };
  }
  if (details.repo && repoName && details.repo.toLowerCase() !== repoName.toLowerCase()) {
    return { status: "wrong_repo", entry, details };
  }
  if (details.issue != null && !referencedIssues.includes(details.issue)) {
    return { status: "wrong_issue", entry, details };
  }
  return { status: "vouched", entry, details };
}

function canModifyEntry(
  records,
  username,
  { repoName = "", isRepoAdmin = false, action = "vouch", orgWide = false, defaultPlatform = "github" } = {},
) {
  if (isRepoAdmin) {
    return { allowed: true, reason: "" };
  }
  if (action === "denounce") {
    return { allowed: false, reason: "Only repository admins can denounce accounts." };
  }
  if (orgWide) {
    return { allowed: false, reason: "Only repository admins can grant org-wide vouches." };
  }
  const existing = findEntry(records, username, { defaultPlatform });
  if (!existing) {
    return { allowed: true, reason: "" };
  }
  if (existing.type === "denounce") {
    return { allowed: false, reason: "Only repository admins can modify a blocked account entry." };
  }
  const details = parseDetails(existing.details);
  if (!details.repo) {
    return { allowed: false, reason: "Only repository admins can modify an org-wide vouch entry." };
  }
  if (repoName && details.repo.toLowerCase() !== repoName.toLowerCase()) {
    return {
      allowed: false,
      reason: "Entry is scoped to another repository; only repository admins can modify it.",
    };
  }
  return { allowed: true, reason: "" };
}

function removeUser(records, username, { defaultPlatform = "github" } = {}) {
  const handle = validateUsername(username);
  let removed = false;
  const kept = records.filter((record) => {
    if (handleMatches(record, handle, defaultPlatform)) {
      removed = true;
      return false;
    }
    return true;
  });
  return { records: kept, removed };
}

function upsertVouch(records, username, detailsStr = "", { defaultPlatform = "github" } = {}) {
  const handle = validateUsername(username);
  const { records: without } = removeUser(records, username, { defaultPlatform });
  const cleanDetails = sanitizeReason(detailsStr);
  return sortRecords([
    ...without,
    {
      type: "vouch",
      platform: handle.platform,
      username: handle.username,
      details: cleanDetails || null,
    },
  ]);
}

function upsertDenounce(records, username, reason = "", { defaultPlatform = "github" } = {}) {
  const handle = validateUsername(username);
  const { records: without } = removeUser(records, username, { defaultPlatform });
  const cleanReason = sanitizeReason(reason);
  return sortRecords([
    ...without,
    {
      type: "denounce",
      platform: handle.platform,
      username: handle.username,
      details: cleanReason || null,
    },
  ]);
}

function pruneExpired(records, now = new Date()) {
  const pruned = [];
  const kept = records.filter((record) => {
    if (record.type !== "vouch") {
      return true;
    }
    const details = parseDetails(record.details);
    if (details.expires && isExpired(details.expires, now)) {
      pruned.push(record.username);
      return false;
    }
    return true;
  });
  return { records: kept, pruned };
}

function shouldRemoveOnMerge(
  records,
  username,
  { repoName = "", referencedIssues = [], defaultPlatform = "github" } = {},
) {
  const entry = findEntry(records, username, { defaultPlatform });
  if (!entry || entry.type !== "vouch") {
    return false;
  }
  const details = parseDetails(entry.details);
  if (!details.once) {
    return false;
  }
  if (details.repo && repoName && details.repo.toLowerCase() !== repoName.toLowerCase()) {
    return false;
  }
  if (details.issue != null && referencedIssues.length > 0 && !referencedIssues.includes(details.issue)) {
    return false;
  }
  return true;
}

function parseCommandComment(body) {
  const lines = String(body || "")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .split("\n");
  const firstLine = (lines.find((line) => line.trim().length > 0) || "").trim();
  if (!firstLine) {
    return null;
  }

  const match = firstLine.match(/^!(vouch|unvouch|denounce)(?:\s+(.*))?$/i);
  if (!match) {
    return null;
  }

  const action = match[1].toLowerCase();
  const rest = (match[2] || "").trim();

  if (action === "unvouch") {
    if (!rest) {
      return { action, user: null, duration: "", issue: null, permanent: false, keepAfterMerge: false, orgWide: false, reason: "" };
    }
    const userMatch = rest.match(/^@(\S+)$/);
    if (!userMatch) {
      return null;
    }
    return {
      action,
      user: userMatch[1],
      duration: "",
      issue: null,
      permanent: false,
      keepAfterMerge: false,
      orgWide: false,
      reason: "",
    };
  }

  if (action === "denounce") {
    if (!rest) {
      return { action, user: null, duration: "", issue: null, permanent: false, keepAfterMerge: false, orgWide: false, reason: "" };
    }
    const parts = rest.match(/^@(\S+)(?:\s+(.*))?$/);
    if (parts) {
      return {
        action,
        user: parts[1],
        duration: "",
        issue: null,
        permanent: false,
        keepAfterMerge: false,
        orgWide: false,
        reason: sanitizeReason(parts[2] || ""),
      };
    }
    return {
      action,
      user: null,
      duration: "",
      issue: null,
      permanent: false,
      keepAfterMerge: false,
      orgWide: false,
      reason: sanitizeReason(rest),
    };
  }

  const tokens = rest ? rest.split(/\s+/) : [];
  let idx = 0;
  let user = null;
  if (tokens[idx] && tokens[idx].startsWith("@") && tokens[idx].length > 1) {
    user = tokens[idx].slice(1);
    idx += 1;
  }

  let duration = "";
  let issue = null;
  let permanent = false;
  let keepAfterMerge = false;
  let orgWide = false;
  const reasonTokens = [];

  for (; idx < tokens.length; idx += 1) {
    const token = tokens[idx];
    const lower = token.toLowerCase();

    if (reasonTokens.length === 0) {
      if (lower === "permanent") {
        permanent = true;
        continue;
      }
      if (lower === "keep") {
        keepAfterMerge = true;
        continue;
      }
      if (lower === "org") {
        orgWide = true;
        continue;
      }
      const issueToken = token.match(/^(?:issue[:=])?#(\d+)$/i) || token.match(/^issue[:=](\d+)$/i);
      if (issueToken && issue === null) {
        issue = Number(issueToken[1]);
        continue;
      }
      if (
        !duration &&
        (/^\d+[hdw]$/i.test(token) ||
          /^(?:days|duration)[:=]\d+[hdw]?$/i.test(token) ||
          /^(?:until[:=])?\d{4}-\d{2}-\d{2}$/i.test(token))
      ) {
        duration = token;
        continue;
      }
    }
    reasonTokens.push(token);
  }

  return {
    action: "vouch",
    user,
    duration,
    issue,
    permanent,
    keepAfterMerge,
    orgWide,
    reason: sanitizeReason(reasonTokens.join(" ")),
  };
}

function parseOpenPrCommand(body) {
  const lines = String(body || "")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .split("\n");
  const firstIdx = lines.findIndex((line) => line.trim().length > 0);
  if (firstIdx === -1) {
    return null;
  }

  const firstLine = lines[firstIdx].trim();
  const match = firstLine.match(/^!open-pr(?:\s+(.*))?$/i);
  if (!match) {
    return null;
  }

  const usage = "Usage: `!open-pr <branch> <type(scope): title>` (for example `!open-pr fix-1234 fix(cli): handle missing env`).";
  const rest = (match[1] || "").trim();
  if (!rest) {
    return { valid: false, error: usage };
  }

  const spaceIdx = rest.search(/\s/);
  if (spaceIdx === -1) {
    return { valid: false, error: usage };
  }

  const headSpec = rest.slice(0, spaceIdx).trim();
  const rawTitle = rest.slice(spaceIdx + 1).trim();
  const title = sanitizeReason(rawTitle, MAX_TITLE_LENGTH);

  let owner = null;
  let branchRaw = headSpec;
  const colonParts = headSpec.split(":");
  if (colonParts.length > 2) {
    return { valid: false, error: `Invalid branch specification: \`${headSpec}\`. ${usage}` };
  }
  if (colonParts.length === 2) {
    const rawOwner = colonParts[0].trim();
    if (!rawOwner || rawOwner.includes(":")) {
      return { valid: false, error: `Invalid fork owner in \`${headSpec}\`. ${usage}` };
    }
    try {
      const parsedOwner = validateUsername(rawOwner);
      if (parsedOwner.platform) {
        return { valid: false, error: `Invalid fork owner in \`${headSpec}\`. ${usage}` };
      }
      owner = parsedOwner.username;
    } catch {
      return { valid: false, error: `Invalid GitHub username in \`${headSpec}\`. ${usage}` };
    }
    branchRaw = colonParts[1].trim();
  }

  let branch;
  try {
    branch = validateBranchName(branchRaw);
  } catch {
    return { valid: false, error: `Invalid branch name \`${branchRaw}\`. ${usage}` };
  }

  if (!isValidConventionalTitle(title)) {
    return {
      valid: false,
      error: `PR title must follow Conventional Commits (\`<type>(<optional scope>): <subject>\`, allowed types: ${CONVENTIONAL_TYPES.join(", ")}).`,
    };
  }

  const extraLines = lines.slice(firstIdx + 1).join("\n").trim();
  const prBody = extraLines.length > MAX_PR_BODY_LENGTH
    ? extraLines.slice(0, MAX_PR_BODY_LENGTH).trimEnd()
    : extraLines;

  return {
    valid: true,
    owner,
    branch,
    title,
    body: prBody,
  };
}

function extractVouchedAuthor(prBody) {
  const match = String(prBody || "").match(VOUCHED_AUTHOR_RE);
  if (!match) {
    return null;
  }
  try {
    const parsed = validateUsername(match[1]);
    return parsed.platform ? null : parsed.username;
  } catch {
    return null;
  }
}

function formatCoAuthorLine(name, email) {
  const cleanName = sanitizeReason(String(name || "").replace(/[<>]/g, ""), 120);
  const cleanEmail = sanitizeReason(String(email || "").replace(/[<>]/g, ""), 200).replace(/\s+/g, "");
  if (!cleanName || !cleanEmail || !cleanEmail.includes("@")) {
    return null;
  }
  return `Co-authored-by: ${cleanName} <${cleanEmail}>`;
}

module.exports = {
  CONVENTIONAL_TYPES,
  DEFAULT_HEADER,
  buildDetails,
  canModifyEntry,
  checkEntry,
  extractReferencedIssues,
  extractVouchedAuthor,
  findEntry,
  formatCoAuthorLine,
  formatTrustdown,
  isExpired,
  isValidConventionalTitle,
  parseCommandComment,
  parseDetails,
  parseOpenPrCommand,
  parsePositiveInt,
  parseTrustdown,
  pruneExpired,
  removeUser,
  resolveExpiry,
  resolveVouchTarget,
  sanitizeReason,
  shouldRemoveOnMerge,
  splitRepoSlug,
  upsertDenounce,
  upsertVouch,
  validateBranchName,
  validateUsername,
};
