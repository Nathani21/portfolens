import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Footer from "./footer";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  // Link previews need full addresses. The pictures are the opengraph-image.png files.
  metadataBase: new URL("https://portfolens-nathani.vercel.app"),
  title: "Portfolens",
  description: "Ask about your stocks, and AI picks the view that answers your question",
  // No title or description here: each page's own are used
  openGraph: { type: "website", siteName: "Portfolens" },
  twitter: { card: "summary_large_image" },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        {children}
        <Footer />
      </body>
    </html>
  );
}
