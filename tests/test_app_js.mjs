import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const appHelpers = require("../static/app.js");

test("isPort25BlockedBatch triggers when every Gmail address is unknown due to port 25", () => {
  const blocked = [
    {
      email: "a@gmail.com",
      status: "unknown",
      detail: "Could not reach Google's mail server on port 25 (TimeoutError)",
    },
    {
      email: "b@googlemail.com",
      status: "unknown",
      detail: "Could not reach Google's mail server on port 25 (TimeoutError)",
    },
  ];
  assert.equal(appHelpers.isPort25BlockedBatch(blocked, false), true);
  // While still checking, do not show final blocked-batch warning prematurely
  assert.equal(appHelpers.isPort25BlockedBatch(blocked, true), false);
});

test("isPort25BlockedBatch allows invalid non-Gmail entries alongside blocked Gmail entries", () => {
  const mixedInvalid = [
    {
      email: "a@gmail.com",
      status: "unknown",
      detail: "Could not reach Google's mail server on port 25 (OSError)",
    },
    {
      email: "me@yahoo.com",
      status: "invalid",
      detail: "Not a Gmail address",
    },
  ];
  assert.equal(appHelpers.isPort25BlockedBatch(mixedInvalid, false), true);
});

test("isPort25BlockedBatch stays false if any Gmail succeeded or failed without port 25", () => {
  const partialSuccess = [
    { email: "a@gmail.com", status: "active", detail: "250 2.1.5 OK" },
    {
      email: "b@gmail.com",
      status: "unknown",
      detail: "Could not reach Google's mail server on port 25 (OSError)",
    },
  ];
  assert.equal(appHelpers.isPort25BlockedBatch(partialSuccess, false), false);

  const rateLimited = [
    {
      email: "a@gmail.com",
      status: "unknown",
      detail: "421 4.7.0 Try again later",
    },
  ];
  assert.equal(appHelpers.isPort25BlockedBatch(rateLimited, false), false);

  const onlyInvalid = [
    { email: "me@yahoo.com", status: "invalid", detail: "Not a Gmail address" },
  ];
  assert.equal(appHelpers.isPort25BlockedBatch(onlyInvalid, false), false);
  assert.equal(appHelpers.isPort25BlockedBatch([], false), false);
});

test("extractEmails strips passwords after ---- and deduplicates case-insensitively", () => {
  const input = [
    "Postmaster@gmail.com----secret123----backup@yahoo.com",
    "postmaster@gmail.com",
    "support@gmail.com, test@gmail.com; me@yahoo.com",
  ].join("\n");

  assert.deepEqual(appHelpers.extractEmails(input), [
    "postmaster@gmail.com",
    "support@gmail.com",
    "test@gmail.com",
    "me@yahoo.com",
  ]);
});

test("shouldShowCooldownNote triggers only after finishing a batch of > 50 addresses", () => {
  const fifty = Array.from({ length: 50 }, (_, i) => ({
    email: `u${i}@gmail.com`,
    status: "active",
    detail: "250 OK",
  }));
  const fiftyOne = [
    ...fifty,
    { email: "u50@gmail.com", status: "not_found", detail: "550 5.1.1" },
  ];

  assert.equal(appHelpers.shouldShowCooldownNote(fifty, false), false);
  assert.equal(appHelpers.shouldShowCooldownNote(fiftyOne, true), false);
  assert.equal(appHelpers.shouldShowCooldownNote(fiftyOne, false), true);
});

test("formatEtaText estimates ~1 second per remaining address in EN and ZH", () => {
  assert.equal(appHelpers.formatEtaText(0, "en"), "");
  assert.equal(appHelpers.formatEtaText(15, "en"), "~15s left");
  assert.equal(appHelpers.formatEtaText(88, "en"), "~1m 28s left");
  assert.equal(appHelpers.formatEtaText(15, "zh"), "预计约 15 秒");
  assert.equal(appHelpers.formatEtaText(88, "zh"), "预计约 1 分 28 秒");
});
