import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "S.E.R.A. OS — Synthetic Executive & Responsive Assistant",
  description:
    "A sovereign AI operating system that works across all your devices. Persistent memory, multimodal perception, and autonomous task execution.",
  keywords: ["AI", "assistant", "SERA", "operating system", "cloud-native"],
  authors: [{ name: "Sumeet" }],
  openGraph: {
    title: "S.E.R.A. OS",
    description: "Your sovereign AI operating system",
    type: "website",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  themeColor: "#0a0a0f",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-sera-bg text-sera-text antialiased">
        {/* Ambient background glow */}
        <div className="ambient-glow" style={{ top: "-200px", left: "-200px" }} />
        <div
          className="ambient-glow"
          style={{
            bottom: "-200px",
            right: "-200px",
            background:
              "radial-gradient(circle, rgba(34,211,238,0.06) 0%, transparent 70%)",
          }}
        />

        {children}
      </body>
    </html>
  );
}
