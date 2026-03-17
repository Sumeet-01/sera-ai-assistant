"use client";
/**
 * App Router global error handler — catches errors in layout.tsx itself.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body style={{ background: "#0a0a14", color: "#ff4444", padding: 40, fontFamily: "monospace" }}>
        <h1 style={{ color: "#00f5ff" }}>S.E.R.A — Global Error</h1>
        <p style={{ fontSize: 18, marginTop: 16 }}>{error.message}</p>
        <pre style={{ color: "#666", fontSize: 12, marginTop: 16, whiteSpace: "pre-wrap" }}>
          {error.stack}
        </pre>
        <button
          onClick={reset}
          style={{
            marginTop: 24,
            padding: "8px 20px",
            background: "#00f5ff22",
            border: "1px solid #00f5ff",
            color: "#00f5ff",
            cursor: "pointer",
          }}
        >
          RETRY
        </button>
      </body>
    </html>
  );
}
