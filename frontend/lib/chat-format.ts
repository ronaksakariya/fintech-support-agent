const cardNumberPattern = /(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)/g;

export function maskUserText(value: string): string {
  return value.replace(cardNumberPattern, (match) => {
    const digits = match.replace(/\D/g, "");
    return digits.length >= 13 && digits.length <= 19 ? "[CARD NUMBER REDACTED]" : match;
  });
}
