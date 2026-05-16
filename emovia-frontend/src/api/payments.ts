// src/api/payments.ts
// REST API client for payments and billing.
// Backend not yet implemented – endpoints are placeholders for future integration.
// Based on typical Stripe/PayPal billing patterns.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Types
// ============================================================================

export type PaymentMethodType = 'card' | 'bank_account' | 'paypal';
export type CardBrand = 'visa' | 'mastercard' | 'amex' | 'discover' | 'jcb' | 'unionpay';
export type SubscriptionStatus = 'active' | 'canceled' | 'past_due' | 'incomplete' | 'trialing';
export type InvoiceStatus = 'draft' | 'open' | 'paid' | 'uncollectible' | 'void';
export type BillingPeriod = 'monthly' | 'yearly';

// Payment Method
export interface PaymentMethod {
  id: string;
  type: PaymentMethodType;
  is_default: boolean;
  // Card details
  card_last4?: string;
  card_brand?: CardBrand;
  card_exp_month?: number;
  card_exp_year?: number;
  // Bank account
  bank_last4?: string;
  bank_name?: string;
  // PayPal
  paypal_email?: string;
  // Metadata
  created_at: string;
  updated_at: string;
}

export interface AddPaymentMethodPayload {
  payment_method_id: string;     // Stripe/PayPal payment method ID
  set_as_default?: boolean;
}

export interface SetDefaultPaymentMethodPayload {
  payment_method_id: string;
}

// Subscription Plan (product catalog)
export interface SubscriptionPlan {
  id: string;
  name: string;
  description: string;
  price_monthly?: number;
  price_yearly?: number;
  currency: string;              // e.g., 'usd', 'eur'
  features: string[];
  is_active: boolean;
}

// User's current subscription
export interface Subscription {
  id: string;
  plan_id: string;
  plan_name: string;
  status: SubscriptionStatus;
  current_period_start: string;
  current_period_end: string;
  cancel_at_period_end: boolean;
  cancelled_at?: string;
  trial_end?: string;
  payment_method_id?: string;
  created_at: string;
  updated_at: string;
}

export interface UpdateSubscriptionPayload {
  plan_id: string;
  billing_period: BillingPeriod;
}

export interface CancelSubscriptionPayload {
  cancel_at_period_end?: boolean;  // true = cancel at end, false = immediate (if allowed)
}

// Invoice
export interface Invoice {
  id: string;
  number: string;
  status: InvoiceStatus;
  amount_due: number;
  amount_paid: number;
  amount_remaining: number;
  currency: string;
  description?: string;
  invoice_pdf_url?: string;
  hosted_invoice_url?: string;
  due_date?: string;
  paid_at?: string;
  period_start?: string;
  period_end?: string;
  lines: InvoiceLineItem[];
  created_at: string;
}

export interface InvoiceLineItem {
  id: string;
  description: string;
  quantity: number;
  unit_amount: number;
  amount: number;
  period_start?: string;
  period_end?: string;
}

// Billing portal session (for Stripe Customer Portal)
export interface BillingPortalSession {
  url: string;
}

// Checkout session (for one-time payment or subscription)
export interface CheckoutSession {
  id: string;
  url: string;
}

export interface CreateCheckoutPayload {
  plan_id?: string;              // for subscription
  billing_period?: BillingPeriod;
  success_url: string;
  cancel_url: string;
}

// ============================================================================
// Helper: build URL with query parameters
// ============================================================================
function buildUrl(base: string, params?: Record<string, any>): string {
  if (!params) return base;
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      searchParams.append(key, String(value));
    }
  });
  const queryString = searchParams.toString();
  return queryString ? `${base}?${queryString}` : base;
}

// ============================================================================
// API Client
// ============================================================================

export const paymentsApi = {
  // -------------------------------------------------------------------------
  // Payment Methods
  // -------------------------------------------------------------------------
  getPaymentMethods: (): Promise<PaymentMethod[]> =>
    apiClient.get('/api/payments/payment-methods/'),

  addPaymentMethod: (data: AddPaymentMethodPayload): Promise<PaymentMethod> =>
    apiClient.post('/api/payments/payment-methods/', data),

  setDefaultPaymentMethod: (data: SetDefaultPaymentMethodPayload): Promise<{ detail: string }> =>
    apiClient.post('/api/payments/payment-methods/default/', data),

  deletePaymentMethod: (paymentMethodId: string): Promise<void> =>
    apiClient.delete(`/api/payments/payment-methods/${paymentMethodId}/`),

  // -------------------------------------------------------------------------
  // Subscription Plans (catalog)
  // -------------------------------------------------------------------------
  getSubscriptionPlans: (params?: { active_only?: boolean }): Promise<SubscriptionPlan[]> =>
    apiClient.get(buildUrl('/api/payments/plans/', params)),

  getSubscriptionPlan: (planId: string): Promise<SubscriptionPlan> =>
    apiClient.get(`/api/payments/plans/${planId}/`),

  // -------------------------------------------------------------------------
  // Current User's Subscription
  // -------------------------------------------------------------------------
  getCurrentSubscription: (): Promise<Subscription | null> =>
    apiClient.get('/api/payments/subscription/'),

  createSubscription: (data: UpdateSubscriptionPayload): Promise<Subscription> =>
    apiClient.post('/api/payments/subscription/', data),

  updateSubscription: (data: UpdateSubscriptionPayload): Promise<Subscription> =>
    apiClient.patch('/api/payments/subscription/', data),

  cancelSubscription: (data?: CancelSubscriptionPayload): Promise<Subscription> =>
    apiClient.post('/api/payments/subscription/cancel/', data || {}),

  // -------------------------------------------------------------------------
  // Invoices
  // -------------------------------------------------------------------------
  getInvoices: (params?: { page?: number; page_size?: number; status?: InvoiceStatus }): Promise<PaginatedResponse<Invoice>> =>
    apiClient.get(buildUrl('/api/payments/invoices/', params)),

  getInvoice: (invoiceId: string): Promise<Invoice> =>
    apiClient.get(`/api/payments/invoices/${invoiceId}/`),

  getUpcomingInvoice: (): Promise<Invoice> =>
    apiClient.get('/api/payments/invoices/upcoming/'),

  // -------------------------------------------------------------------------
  // Checkout & Billing Portal (for redirects)
  // -------------------------------------------------------------------------
  createCheckoutSession: (data: CreateCheckoutPayload): Promise<CheckoutSession> =>
    apiClient.post('/api/payments/create-checkout-session/', data),

  createBillingPortalSession: (returnUrl: string): Promise<BillingPortalSession> =>
    apiClient.post('/api/payments/create-portal-session/', { return_url: returnUrl }),
};