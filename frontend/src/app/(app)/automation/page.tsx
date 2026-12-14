"use client";

import { Zap, Plus } from "lucide-react";
import { motion } from "framer-motion";

export default function AutomationPage() {
  return (
    <div className="p-6 max-w-5xl mx-auto">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-sera-text flex items-center gap-3">
            <Zap className="w-6 h-6 text-sera-cyan" />
            Automation Hub
          </h1>
          <p className="text-sm text-sera-muted mt-1">
            Create and manage automated workflows
          </p>
        </div>
        <button className="sera-btn-primary">
          <Plus className="w-4 h-4" />
          New Automation
        </button>
      </div>

      <motion.div
        className="glass-card p-12 text-center"
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <Zap className="w-12 h-12 text-sera-muted/30 mx-auto mb-4" />
        <h3 className="text-lg font-medium text-sera-text mb-2">
          No automations yet
        </h3>
        <p className="text-sm text-sera-muted max-w-md mx-auto">
          Automations let SERA perform tasks on a schedule or in response to
          triggers. The full automation engine will be available in Phase 3.
        </p>
      </motion.div>
    </div>
  );
}
