"use client";
import React from "react";

interface State {
  hasError: boolean;
  error: Error | null;
}

export default class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  State
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error("[S.E.R.A ErrorBoundary]", error, info.componentStack);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            background: "#0a0a14",
            color: "#ff4444",
            padding: 40,
            fontFamily: "monospace",
            whiteSpace: "pre-wrap",
            height: "100vh",
            overflow: "auto",
          }}
        >
          <h1 style={{ color: "#00f5ff", marginBottom: 16 }}>
            S.E.R.A — Runtime Error
          </h1>
          <p style={{ color: "#ff6666", fontSize: 18, marginBottom: 8 }}>
            {this.state.error?.message}
          </p>
          <pre style={{ color: "#888", fontSize: 12 }}>
            {this.state.error?.stack}
          </pre>
        </div>
      );
    }
    return this.props.children;
  }
}
