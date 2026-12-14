"use client";
/**
 * App Router error boundary — catches runtime errors in page.tsx.
 */
export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div
      style={{
        background: "#0a0a14",
        color: "#ff4444",
        padding: 40,
        fontFamily: "monospace",
        height: "100vh",
        overflow: "auto",
      }}
    >
      <h1 style={{ color: "#00f5ff", marginBottom: 16 }}>S.E.R.A — Page Error</h1>
      <p style={{ fontSize: 18 }}>{error.message}</p>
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
    </div>
  );
}
