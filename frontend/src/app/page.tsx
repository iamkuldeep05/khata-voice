"use client";

import React, { useEffect, useState } from "react";

import { LoginForm } from "@/components/LoginForm";
import { OperationsDashboard } from "@/components/OperationsDashboard";
import { VoiceAssistant } from "@/components/VoiceAssistant";
import { authApi, clearAuthToken, getAuthToken, type AuthUser } from "@/lib/auth";

export default function HomePage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [refreshTrigger, setRefreshTrigger] = useState(0);

  useEffect(() => {
    let active = true;
    const token = getAuthToken();
    if (!token) {
      setCheckingAuth(false);
      return;
    }
    authApi
      .me()
      .then((me) => {
        if (active) setUser(me);
      })
      .catch(() => {
        clearAuthToken();
        if (active) setUser(null);
      })
      .finally(() => {
        if (active) setCheckingAuth(false);
      });

    const handleExpired = () => {
      clearAuthToken();
      setUser(null);
    };
    window.addEventListener("khata-auth-expired", handleExpired);
    return () => {
      active = false;
      window.removeEventListener("khata-auth-expired", handleExpired);
    };
  }, []);

  if (checkingAuth) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        Checking session...
      </div>
    );
  }

  if (!user) {
    return <LoginForm onSuccess={(loggedInUser) => setUser(loggedInUser)} />;
  }

  return (
    <div className="min-h-screen bg-background text-foreground">
      <VoiceAssistant
        user={user}
        onLogout={() => {
          clearAuthToken();
          setUser(null);
        }}
        onStateChange={() => setRefreshTrigger((n) => n + 1)}
      />
      <main className="mx-auto max-w-6xl px-4 pb-12 sm:px-6">
        <OperationsDashboard
          refreshTrigger={refreshTrigger}
          userRole={user.role}
        />
      </main>
    </div>
  );
}
