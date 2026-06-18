import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ShortsForge — Turn long videos into viral shorts",
  description:
    "Paste a YouTube URL and forge viral vertical clips — fully local, no uploads, no cloud.",
  applicationName: "ShortsForge",
  keywords: [
    "YouTube shorts",
    "video clips",
    "vertical video",
    "AI highlights",
    "local",
  ],
  authors: [{ name: "ShortsForge" }],
};

export const viewport: Viewport = {
  themeColor: "#0a0a12",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <div className="bg-aurora" aria-hidden="true">
          <span className="blob blob-violet" />
          <span className="blob blob-fuchsia" />
          <span className="blob blob-cyan" />
          <div className="bg-grid" />
        </div>
        {children}
      </body>
    </html>
  );
}
