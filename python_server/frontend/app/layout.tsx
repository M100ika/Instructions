import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "ИТС НУ · Рабочий кабинет",
  description: "Инженерно-техническая служба Назарбаев Университета",
  robots: { index: false, follow: false },
};
export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ru">
      <body>{children}</body>
    </html>
  );
}
