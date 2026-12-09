import { NextIntlClientProvider } from "next-intl";
import { getMessages } from "next-intl/server";
import { notFound } from "next/navigation";
import React from "react";

import { NavigationProgress } from "@/components/layout/NavigationProgress";
import { AuthProvider } from "@/context/AuthContext";
import { StagedFilesProvider } from "@/context/StagedFilesContext";
import { routing } from "@/i18n/routing";

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!routing.locales.includes(locale as "az" | "en" | "ru")) {
    notFound();
  }
  const messages = await getMessages();

  return (
    <html lang={locale}>
      <body>
        <NextIntlClientProvider messages={messages}>
          <NavigationProgress />
          <AuthProvider>
            <StagedFilesProvider>{children}</StagedFilesProvider>
          </AuthProvider>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
