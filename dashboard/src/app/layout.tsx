import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ProjectDock — Infrastructure Control Plane",
  description: "Personal Software Infrastructure, Deployment & Lifecycle Automation Platform",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
