import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import { AppShell } from "@/components/layout/AppShell";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "भू DRISTI — AI Super-Resolution Platform",
  description: "AI-powered satellite imagery super-resolution and validation platform.",
  icons: { icon: "/brand-logo.png" },
};

const themeInitScript = `
(function() {
  try {
    var dark = false;
    var raw = localStorage.getItem('bhudristi_user') || localStorage.getItem('ip-sakti-user');
    if (raw) {
      var parsed = JSON.parse(raw);
      if (parsed && typeof parsed.darkMode === 'boolean') {
        dark = parsed.darkMode;
      } else {
        dark = localStorage.getItem('bhudristi_dark_mode') === 'true';
      }
    } else {
      dark = localStorage.getItem('bhudristi_dark_mode') === 'true';
    }
    if (dark) {
      document.documentElement.classList.add('dark');
      document.documentElement.style.colorScheme = 'dark';
    } else {
      document.documentElement.classList.remove('dark');
      document.documentElement.style.colorScheme = 'light';
    }
  } catch (e) {}
})();
`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body className="font-sans">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
