// Framework-free helpers for turning a fetch Response into a browser file
// download. Kept dependency-free (.mjs) so the download handling can be unit
// tested with Node's built-in test runner, without a browser or test framework.

// Extract a download filename from a Content-Disposition header, preferring
// the RFC 5987 encoded form when present.
export function filenameFromDisposition(header) {
  if (!header) return null;
  const encoded = header.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);
  if (encoded) {
    const raw = encoded[1].trim().replace(/^"|"$/g, "");
    try {
      return decodeURIComponent(raw);
    } catch {
      return raw;
    }
  }
  const plain = header.match(/filename\s*=\s*"?([^";]+)"?/i);
  return plain ? plain[1].trim() : null;
}

// Turn a PDF endpoint response into { blob, filename }. Backend JSON errors are
// surfaced as thrown Errors (never handed back as a downloadable "PDF").
export async function parsePdfResponse(res) {
  if (!res.ok) {
    let detail;
    try {
      const data = await res.json();
      detail = data.detail || data.message;
    } catch {
      // Non-JSON error body — fall through to the status-based message.
    }
    const err = new Error(
      typeof detail === "string" && detail
        ? detail
        : `Failed to generate PDF (${res.status})`
    );
    err.status = res.status;
    throw err;
  }
  const blob = await res.blob();
  if (!blob || typeof blob.size !== "number" || blob.size === 0) {
    throw new Error("Server returned an empty PDF");
  }
  const header = await blob.slice(0, 5).text();
  if (header !== "%PDF-") {
    throw new Error("Server returned invalid PDF content");
  }
  return {
    blob,
    filename: filenameFromDisposition(res.headers.get("Content-Disposition")),
  };
}

// Trigger a browser download for a Blob using a temporary anchor element.
export function triggerDownload(blob, filename, doc = document, urlApi = URL) {
  const url = urlApi.createObjectURL(blob);
  const link = doc.createElement("a");
  link.href = url;
  link.download = filename;
  doc.body.appendChild(link);
  link.click();
  link.remove();
  urlApi.revokeObjectURL(url);
}
