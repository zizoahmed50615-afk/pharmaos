'use client';

import { create } from 'zustand';

/**
 * Minimal toast store (CLAUDE.md UX rule: success feedback via a toast, and NO
 * browser alert/confirm). Toasts auto-dismiss; the Toaster component renders them.
 */
export type ToastTone = 'success' | 'error' | 'info';

/**
 * A toast that carries one way out. It exists for refusals the person reading
 * them can clear themselves — a sale with no drawer open — where the sentence
 * says what is wrong and the button does the safe half of it. It is deliberately
 * ONE action: a toast is read in a queue, and two buttons in one is a decision
 * nobody makes at a counter.
 */
export interface ToastAction {
  label: string;
  onClick: () => void;
}

export interface Toast {
  id: number;
  tone: ToastTone;
  message: string;
  action?: ToastAction;
}

interface ToastState {
  toasts: Toast[];
  push: (tone: ToastTone, message: string, action?: ToastAction) => void;
  dismiss: (id: number) => void;
}

let _seq = 0;

export const useToasts = create<ToastState>((set) => ({
  toasts: [],
  push: (tone, message, action) => {
    const id = ++_seq;
    set((s) => ({ toasts: [...s.toasts, { id, tone, message, action }] }));
    // Three seconds is enough to read a confirmation and too short to read a
    // refusal and reach for its button: an actionable toast stays four times as
    // long, because it is a control the cashier has to find and press.
    const life = action ? 12_000 : 3000;
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), life);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

export const toast = {
  success: (m: string) => useToasts.getState().push('success', m),
  error: (m: string) => useToasts.getState().push('error', m),
  info: (m: string) => useToasts.getState().push('info', m),
  /** A refusal with one way out: the sentence, and the safe action beside it. */
  action: (m: string, action: ToastAction) => useToasts.getState().push('error', m, action),
};
