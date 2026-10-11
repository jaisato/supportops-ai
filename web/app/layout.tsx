import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "SupportOps AI · Centro de operaciones",
  description: "Soporte con evidencias y acciones supervisadas",
};
export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
