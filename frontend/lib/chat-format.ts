const references = /(\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b|\bTX-[\da-f]{24}\b)/i;
const cardNumber = /(?<!\p{Nd})(?:\p{Nd}[ \t\u00a0-]?){12,18}\p{Nd}(?!\p{Nd})/gu;
const passcode = /\b(?:otp|verification code|one[- ]time (?:password|passcode))\s*(?:(?:is\b\s*[:=]?|[:=])\s*)?\p{Nd}{4,8}\b/giu;
const pin = /\b(pin|cvv|cvc)\s*(?:(?:is\b\s*[:=]?|[:=])\s*)?\p{Nd}{3,8}\b/giu;
const password = /\bpassword\s*(?:is\b\s*[:=]?|[:=])\s*\S+/gi;

export function maskUserText(value: string): string {
  const masked = value.replace(passcode, "OTP [REDACTED]")
    .replace(pin, "$1 [REDACTED]")
    .replace(password, "password [REDACTED]");
  return masked.split(references).map((part, index) =>
    index % 2 === 0 ? part.replace(cardNumber, "[CARD NUMBER REDACTED]") : part
  ).join("");
}
