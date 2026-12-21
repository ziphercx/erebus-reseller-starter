export function createPricingConfig(env = process.env) {
  let overrides = {};
  if (env.PRICE_OVERRIDES_JSON) {
    try {
      const parsed = JSON.parse(env.PRICE_OVERRIDES_JSON);
      if (parsed && typeof parsed === "object") overrides = parsed;
    } catch {
      // Ignore malformed JSON override and fall back to strategy
    }
  }

  return {
    strategy: env.PRICE_STRATEGY === "markup" ? "markup" : "regular",
    markupThb: Math.max(0, Number(env.PRICE_MARKUP_THB || 0)),
    markupPct: Math.max(0, Number(env.PRICE_MARKUP_PCT || 0)),
    overrides,
  };
}

export function computeSellPrice(plan, pricing) {
  const override = pricing.overrides[plan.id] ?? pricing.overrides[plan.slug];
  if (Number.isFinite(Number(override)) && Number(override) > 0) {
    return Math.ceil(Number(override));
  }

  if (pricing.strategy === "markup") {
    const base = Number(plan.reseller_price_thb || 0);
    const withPct = base * (1 + pricing.markupPct / 100);
    return Math.max(1, Math.ceil(withPct + pricing.markupThb));
  }

  return Math.max(1, Math.ceil(Number(plan.regular_price_thb || plan.reseller_price_thb || 1)));
}
