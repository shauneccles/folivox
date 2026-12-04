// How numbers, prices, times and dates are written (review, structure: copy.ts keeps the words, these the formats).

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A day (`d`), with its year only when it isn't this year's: "28 Nov", "3 Jan 2025". */
export function day(d: Date, today: Date): string {
  const year = d.getFullYear() === today.getFullYear() ? "" : ` ${d.getFullYear()}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${year}`;
}

/** A whole count with thousands marked: "1,240". */
export function count(n: number): string {
  return Math.round(n).toLocaleString("en");
}

/** A time of day, 24-hour: "09:05". */
export function hhmm(d: Date): string {
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** A place in a sound, minutes and seconds: "1:05". */
export function clock(s: number): string {
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}

/** 1st, 2nd, 3rd, 4th … 11th, 12th, 13th, 21st. */
export function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  const end = teen ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${end}`;
}

/** A length of time, to the minute and at least one: "4 min", "1 h 5 min". */
export function duration(s: number): string {
  const m = Math.max(1, Math.round(s / 60));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
}

/** When a job was made (`created`: seconds since 1970): "today 20:41", "28 Nov, 09:05", "3 Jan 2025, 09:05". */
export function madeAt(created: number, now: number = Date.now()): string {
  const d = new Date(created * 1000);
  const today = new Date(now);
  return d.toDateString() === today.toDateString() ? `today ${hhmm(d)}` : `${day(d, today)}, ${hhmm(d)}`;
}

/** When a voice was last checked: "today 20:41", "28 Nov 09:05". */
export function checkedWhen(unix: number, now: Date = new Date()): string {
  const d = new Date(unix * 1000);
  return d.toDateString() === now.toDateString() ? `today ${hhmm(d)}` : `${day(d, now)} ${hhmm(d)}`;
}

/** A model's short name for a sentence ("Claude"); a model id that is no name ("gemma4:31b-it-qat"), or none (a
 *  guest's), reads as the book's model. */
export function modelName(label: string | null): string {
  const first = label?.split(" ")[0] ?? "";
  return /^[A-Z][A-Za-z]+$/.test(first) ? first : "The book's model";
}

/** Whole cents, from dollars that carry float dust (0.07 * 100 is 7.000000000000001). */
const cents = (usd: number) => Math.round(usd * 1e6) / 1e4;

/** Dollars for a number box, to the cent and never above `usd` (a cap's ceiling): 4.1, not 4.09 (review m1). */
export function dollars(usd: number): string {
  return String(Math.floor(cents(usd)) / 100);
}

/** A price, the one format (review I7): dollars to the cent, rounded up, so something that costs is never "$0.00". The
 *  server's messages say prices the same way (allowance.money). */
export function price(usd: number): string {
  const c = Math.ceil(cents(usd));
  return `$${((usd > 0 ? Math.max(1, c) : c) / 100).toFixed(2)}`;
}

/** An amount held (left, spent, an allowance): dollars to the cent, rounded down, never more than there is. */
export function amount(usd: number): string {
  return `$${(Math.floor(cents(usd)) / 100).toFixed(2)}`;
}

/** A chapter's title as the book gives it, unless it is all in capitals ("PART ONE. CHAPTER 1"): then in plain
 *  sentence case, Roman numerals kept ("Part one. Chapter 1", "Chapter IV"). Shown in the chapter list and wherever
 *  a chapter is named (review L5). */
export function chapterTitle(title: string): string {
  const letters = title.replace(/[^\p{L}]/gu, "");
  if (letters.length < 2 || title !== title.toUpperCase() || title === title.toLowerCase()) return title;
  let start = true;
  return title.split(/(\s+)/).map((word) => {
    if (/^\s+$/.test(word)) return word;
    const bare = word.replace(/[.:,;!?]+$/, "");
    const roman = bare !== "" && /^M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$/.test(bare);
    const out = roman ? word : start ? word.charAt(0) + word.slice(1).toLowerCase() : word.toLowerCase();
    start = /[.:!?]$/.test(word);
    return out;
  }).join("");
}
