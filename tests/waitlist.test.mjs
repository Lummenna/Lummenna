// Tests for the Cloudflare Pages Function at functions/api/waitlist.js.
//
// Run with the Node test runner — no dependencies, no build step:
//   node --test tests/waitlist.test.mjs
// CI runs this in .github/workflows/ci.yml.
//
// Why these exist: the waitlist is the only *application* code on the public
// deployment, and until now it had no coverage at all. tests/test_website.py
// asserts the FORM (same-origin, consent, honeypot field, no JS); this file
// asserts the HANDLER — the branches that decide whether an address is stored,
// refused, or lost.

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildMessage,
  normaliseEmail,
  onRequestGet,
  onRequestPost,
} from "../functions/api/waitlist.js";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Build a form-encoded POST the way a browser would. */
function formRequest(
  fields,
  { contentType = "application/x-www-form-urlencoded", source = "/community" } = {}
) {
  return new Request(`https://lummenna.com/api/waitlist?source=${encodeURIComponent(source)}`, {
    method: "POST",
    headers: { "content-type": contentType },
    body: new URLSearchParams(fields).toString(),
  });
}

/** Minimal D1 stand-in: records the bound parameters and returns a canned result. */
function fakeDb({ changes = 1, throws = null } = {}) {
  const calls = [];
  return {
    calls,
    prepare(sql) {
      return {
        bind(...params) {
          calls.push({ sql, params });
          return {
            async run() {
              if (throws) throw throws;
              return { meta: { changes } };
            },
          };
        },
      };
    },
  };
}

/** A valid, consented submission. */
function validFields(overrides = {}) {
  return {
    email: "reader@example.com",
    consent: "yes",
    company: "", // honeypot, left empty by humans
    ...overrides,
  };
}

async function locationOf(response) {
  return response.headers.get("location");
}

// ---------------------------------------------------------------------------
// normaliseEmail
// ---------------------------------------------------------------------------

describe("normaliseEmail", () => {
  it("normalises case and surrounding whitespace", () => {
    assert.equal(normaliseEmail("  Reader@Example.COM "), "reader@example.com");
  });

  it("accepts a realistic address", () => {
    assert.equal(normaliseEmail("first.last+tag@sub.example.co.uk"), "first.last+tag@sub.example.co.uk");
  });

  it("rejects an empty or blank value", () => {
    assert.equal(normaliseEmail(""), null);
    assert.equal(normaliseEmail("   "), null);
  });

  it("rejects values with no @, several @, or an internal space", () => {
    assert.equal(normaliseEmail("not-an-address"), null);
    assert.equal(normaliseEmail("a@b@example.com"), null);
    assert.equal(normaliseEmail("a b@example.com"), null);
  });

  it("rejects a domain with no dot, so a bare hostname is not an address", () => {
    assert.equal(normaliseEmail("reader@localhost"), null);
  });

  it("rejects an address longer than the RFC 5321 path limit", () => {
    const long = `${"a".repeat(250)}@example.com`;
    assert.equal(normaliseEmail(long), null);
  });

  it("rejects a non-string rather than coercing it", () => {
    assert.equal(normaliseEmail(undefined), null);
    assert.equal(normaliseEmail(null), null);
    assert.equal(normaliseEmail(42), null);
  });
});

// ---------------------------------------------------------------------------
// buildMessage — header injection is the risk here
// ---------------------------------------------------------------------------

describe("buildMessage", () => {
  it("strips CR and LF from header values so submitted text cannot inject headers", () => {
    const raw = buildMessage({
      from: "from@lummenna.com",
      to: "admin@lummenna.com",
      subject: "hello\r\nBcc: attacker@example.net",
      body: "body",
    });
    const headerLines = raw.split("\r\n\r\n")[0].split("\r\n");
    // The newline is gone, so the injected text stays inside the Subject value
    // (harmless) rather than becoming its own header line.
    assert.deepEqual(
      headerLines.filter((line) => /^bcc:/i.test(line)),
      [],
      "an injected Bcc header became a real header line"
    );
    assert.equal(headerLines.length, 5, "exactly the five intended headers");
    assert.ok(headerLines[2].startsWith("Subject: hello Bcc:"), "the text stayed in the subject value");
  });

  it("separates headers from body with a blank line", () => {
    const raw = buildMessage({ from: "a@b.c", to: "d@e.f", subject: "s", body: "BODY" });
    assert.ok(raw.endsWith("\r\n\r\nBODY"));
  });
});

// ---------------------------------------------------------------------------
// onRequestPost — the branches that decide whether a signup is stored
// ---------------------------------------------------------------------------

describe("onRequestPost", () => {
  it("redirects to /thanks after a valid, consented submission", async () => {
    const response = await onRequestPost({ request: formRequest(validFields()), env: { DB: fakeDb() } });
    assert.equal(response.status, 303);
    assert.equal(await locationOf(response), "/thanks");
  });

  it("writes the normalised address, consent and source", async () => {
    const db = fakeDb();
    await onRequestPost({
      request: formRequest(validFields({ email: "Reader@Example.com" })),
      env: { DB: db },
    });
    assert.equal(db.calls.length, 1);
    const { params } = db.calls[0];
    assert.equal(params[0], "reader@example.com", "address must be stored normalised");
    assert.equal(params[1], 1, "consent must be recorded as 1");
    assert.equal(typeof params[2], "number", "created_at must be unix seconds");
    assert.equal(params[3], "/community", "source is the query parameter");
  });

  it("clamps a long source value instead of trusting the query string", async () => {
    const db = fakeDb();
    const longSource = `/community/${"x".repeat(500)}`;
    const response = await onRequestPost({
      request: formRequest(validFields(), { source: longSource }),
      env: { DB: db },
    });
    assert.equal(response.status, 303);
    assert.equal(db.calls[0].params[3].length, 64, "source must be clamped to 64 chars");
  });

  it("treats a second address as a duplicate and says so in the redirect", async () => {
    const db = fakeDb({ changes: 0 }); // ON CONFLICT DO NOTHING → no row added
    const response = await onRequestPost({ request: formRequest(validFields()), env: { DB: db } });
    assert.equal(response.status, 303);
    assert.equal(await locationOf(response), "/thanks?state=already");
  });

  it("refuses a submission without explicit consent and stores nothing", async () => {
    const db = fakeDb();
    const response = await onRequestPost({
      request: formRequest(validFields({ consent: "" })),
      env: { DB: db },
    });
    assert.equal(response.status, 303);
    assert.equal(await locationOf(response), "/thanks?state=invalid");
    assert.equal(db.calls.length, 0, "an unconsented address must never be written");
  });

  it("silently accepts a honeypot submission so a bot learns nothing", async () => {
    const db = fakeDb();
    const response = await onRequestPost({
      request: formRequest(validFields({ company: "Acme Corp" })),
      env: { DB: db },
    });
    assert.equal(response.status, 303);
    assert.equal(await locationOf(response), "/thanks"); // not the invalid state
    assert.equal(db.calls.length, 0, "a honeypot hit must not reach the database");
  });

  it("rejects an invalid address without writing", async () => {
    const db = fakeDb();
    const response = await onRequestPost({
      request: formRequest(validFields({ email: "not-an-address" })),
      env: { DB: db },
    });
    assert.equal(await locationOf(response), "/thanks?state=invalid");
    assert.equal(db.calls.length, 0);
  });

  it("rejects a non-form content type rather than parsing it", async () => {
    const response = await onRequestPost({
      request: formRequest(validFields(), { contentType: "application/json" }),
      env: { DB: fakeDb() },
    });
    assert.equal(await locationOf(response), "/thanks?state=invalid");
  });

  it("rejects an oversized body before reading it", async () => {
    const request = new Request("https://lummenna.com/api/waitlist", {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: `email=${"a".repeat(5000)}@example.com&consent=yes`,
    });
    const response = await onRequestPost({ request, env: { DB: fakeDb() } });
    assert.equal(await locationOf(response), "/thanks?state=invalid");
  });

  it("fails loudly with 503 when the D1 binding is missing", async () => {
    // The wrangler.toml header records a real outage caused by exactly this.
    // Silent loss is worse than an error: the visitor must not believe they
    // were recorded when they were not.
    const response = await onRequestPost({ request: formRequest(validFields()), env: {} });
    assert.equal(response.status, 503);
    assert.match(await response.text(), /not configured/);
  });

  it("returns 500 when the write itself fails, and does not claim success", async () => {
    const response = await onRequestPost({
      request: formRequest(validFields()),
      env: { DB: fakeDb({ throws: new Error("d1 unavailable") }) },
    });
    assert.equal(response.status, 500);
  });

  it("never lets a mail failure lose an already-committed signup", async () => {
    // notify() swallows its own failure; the signup must still 303 to /thanks.
    const response = await onRequestPost({
      request: formRequest(validFields()),
      env: {
        DB: fakeDb(),
        SEND_EMAIL: { async send() { throw new Error("mail down"); } },
        NOTIFY_FROM: "from@lummenna.com",
      },
    });
    assert.equal(response.status, 303);
    assert.equal(await locationOf(response), "/thanks");
  });
});

// ---------------------------------------------------------------------------
// onRequestGet
// ---------------------------------------------------------------------------

describe("onRequestGet", () => {
  it("sends a direct visit to the form rather than an error page", async () => {
    const response = onRequestGet();
    assert.equal(response.status, 303);
    assert.equal(response.headers.get("location"), "/#download");
  });
});