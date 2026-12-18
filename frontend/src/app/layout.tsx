import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Donna OS — Synthetic Executive & Responsive Assistant",
  description:
    "A sovereign AI operating system that works across all your devices. Persistent memory, multimodal perception, and autonomous task execution.",
  keywords: ["AI", "assistant", "DONNA", "operating system", "cloud-native"],
  authors: [{ name: "Sumeet" }],
  openGraph: {
    title: "Donna OS",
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
      <body className="min-h-screen bg-black text-white antialiased">
        {children}
      </body>
    </html>
  );
}
