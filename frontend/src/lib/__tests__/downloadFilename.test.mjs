import test from "node:test";
import assert from "node:assert/strict";

import {
  filenameFromDisposition,
  parsePdfResponse,
  triggerDownload,
} from "../downloadFilename.mjs";

// ── filenameFromDisposition ──────────────────────────────────────────
test("parses a plain quoted filename", () => {
  assert.equal(
    filenameFromDisposition('attachment; filename="Algebra_video_notes.pdf"'),
    "Algebra_video_notes.pdf"
  );
});

test("parses an unquoted filename", () => {
  assert.equal(
    filenameFromDisposition("attachment; filename=notes.pdf"),
    "notes.pdf"
  );
});

test("prefers the RFC 5987 encoded filename", () => {
  assert.equal(
    filenameFromDisposition(
      "attachment; filename=\"fallback.pdf\"; filename*=UTF-8''caf%C3%A9%20notes.pdf"
    ),
    "café notes.pdf"
  );
});

test("returns null when no filename is present", () => {
  assert.equal(filenameFromDisposition(null), null);
  assert.equal(filenameFromDisposition("attachment"), null);
});

// ── parsePdfResponse ─────────────────────────────────────────────────
test("returns the blob and filename for a successful PDF response", async () => {
  const pdfBytes = "%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< >>\n%%EOF";
  const res = new Response(pdfBytes, {
    status: 200,
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": 'attachment; filename="Algebra_video_notes.pdf"',
    },
  });

  const { blob, filename } = await parsePdfResponse(res);
  assert.equal(filename, "Algebra_video_notes.pdf");
  assert.ok(blob instanceof Blob);
  assert.equal(blob.size, pdfBytes.length);
});

test("rejects an empty PDF response instead of downloading it", async () => {
  const res = new Response("", {
    status: 200,
    headers: { "Content-Type": "application/pdf" },
  });

  await assert.rejects(
    () => parsePdfResponse(res),
    (err) => {
      assert.match(err.message, /empty PDF/i);
      return true;
    }
  );
});

test("rejects a 200 response whose body is not PDF content", async () => {
  const res = new Response(JSON.stringify({ detail: "unexpected JSON" }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });

  await assert.rejects(
    () => parsePdfResponse(res),
    (err) => {
      assert.match(err.message, /invalid PDF/i);
      return true;
    }
  );
});

test("throws the backend detail on a JSON error and never returns a blob", async () => {
  let blobCalled = false;
  const res = new Response(
    JSON.stringify({ detail: "No recording available for this session" }),
    { status: 404, headers: { "Content-Type": "application/json" } }
  );
  // Guard: if the code wrongly treats an error as a download, fail loudly.
  const originalBlob = res.blob.bind(res);
  res.blob = () => {
    blobCalled = true;
    return originalBlob();
  };

  await assert.rejects(
    () => parsePdfResponse(res),
    (err) => {
      assert.equal(err.message, "No recording available for this session");
      assert.equal(err.status, 404);
      return true;
    }
  );
  assert.equal(blobCalled, false);
});

test("falls back to a status message for a non-JSON error body", async () => {
  const res = new Response("<html>Internal error</html>", {
    status: 500,
    headers: { "Content-Type": "text/html" },
  });

  await assert.rejects(
    () => parsePdfResponse(res),
    (err) => {
      assert.match(err.message, /500/);
      assert.equal(err.status, 500);
      return true;
    }
  );
});

// ── triggerDownload ──────────────────────────────────────────────────
test("triggers a download using the supplied filename", () => {
  const calls = [];
  const link = {
    href: "",
    download: "",
    click() {
      calls.push("click");
    },
    remove() {
      calls.push("remove");
    },
  };
  const doc = {
    createElement(tag) {
      calls.push(`create:${tag}`);
      return link;
    },
    body: {
      appendChild() {
        calls.push("append");
      },
    },
  };
  const urlApi = {
    createObjectURL() {
      return "blob:mock-url";
    },
    revokeObjectURL(url) {
      calls.push(`revoke:${url}`);
    },
  };

  triggerDownload(new Blob(["pdf"]), "notes.pdf", doc, urlApi);

  assert.equal(link.download, "notes.pdf");
  assert.equal(link.href, "blob:mock-url");
  assert.deepEqual(calls, [
    "create:a",
    "append",
    "click",
    "remove",
    "revoke:blob:mock-url",
  ]);
});
