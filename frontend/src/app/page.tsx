"use client";

import React, { useState } from "react";

import { OperationsDashboard } from "@/components/OperationsDashboard";
import { VoiceAssistant } from "@/components/VoiceAssistant";

export default function HomePage() {
  const [refreshTrigger, setRefreshTrigger] = useState(0);

  return (
    <div className="min-h-screen bg-background text-foreground">
      <VoiceAssistant
        onStateChange={() => setRefreshTrigger((n) => n + 1)}
      />
      <main className="mx-auto max-w-6xl px-4 pb-12 sm:px-6">
        <OperationsDashboard refreshTrigger={refreshTrigger} />
      </main>
    </div>
  );
}
