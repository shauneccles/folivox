// Every word the page shows lives here, so a translation can replace this file later.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A day (`d`), with its year only when it isn't this year's: "28 Nov", "3 Jan 2025". */
function day(d: Date, today: Date): string {
  const year = d.getFullYear() === today.getFullYear() ? "" : ` ${d.getFullYear()}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${year}`;
}

export const copy = {
  title: "Folivox",
  tagline: "Turn a book into an audiobook.",
  demo: "Demo: this page answers itself. Nothing is sent to a server, and every sound is a test tone.",
  ended: "This page's session has ended. Open the studio again from the link folivox ui printed.",
  loading: "Loading...",
  somethingWentWrong: "Something went wrong. Please try again.",
  failure: {
    details: "Details",
    nativeMissing: "This reader's fast engine isn't installed. Set it up in the classic studio.",
    outOfMemory: "The graphics card ran out of memory. Try again when nothing else is running.",
    noKey: "The online service turned down its key. Check the key in the classic studio.",
    busy: "The online service is busy or out of credit. Try again later.",
    unknown: "Something went wrong while making this.",
  },
  /** What a disabled button waits for: needs(["add a name", "tick the consent box"]) is "Add a name and tick the consent box to continue." */
  needs: (parts: string[]) => {
    const all = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0] ?? "";
    return `${all.charAt(0).toUpperCase()}${all.slice(1)} to continue.`;
  },
  book: {
    heading: "Your book",
    formats: "EPUB, PDF, Word, FB2 or TXT",
    drop: "Drop a book here, or choose a file.",
    choose: "Choose a file",
    paste: "Paste text",
    pasteTitle: "Title (optional)",
    pasteText: "Text",
    pasteUse: "Use this text",
    needText: "paste some text",
    needTitle: "add a title",
    reading: "Reading your book...",
    badType: "This file type can't be read. Use EPUB, FB2, DOCX, PDF, TXT or a ZIP of them.",
    menu: "Book",
    changeItem: "Change book…",
    renameItem: "Rename…",
    editHeading: "Title and author",
    title: "Title",
    author: "Author",
    save: "Save",
    cancel: "Cancel",
    yours: "Your books",
    by: "by",
    chapters: "Chapters",
    allChapters: "All chapters",
    change: "Change book",
    close: "Close",
    selected: (n: number, of: number) => `${n} of ${of} chapters selected`,
    noChapters: "No chapters found in this book.",
    /** Said to a screen reader when a book's chapters arrive. */
    isIn: (title: string, n: number) => `${title} is in: ${n === 1 ? "1 chapter" : `${n} chapters`}.`,
  },
  voice: {
    heading: "Voice",
    // the server's label already says what it costs and where it runs
    reader: (label: string) => `Reader: ${label}`,
    readerField: "Reader",
    librivox: "The built-in voices are LibriVox readers.",
    yours: "Your voices",
    others: "Voices",
    more: "Voices in other languages…",
    noBook: "Choose a book first.",
    /** The voices a reader can't use, said once: "2 voices can't be used with this reader: <why>". */
    cantUseCount: (n: number, reason: string | null) =>
      `${n} ${n === 1 ? "voice" : "voices"} can't be used with this reader${reason ? `: ${reason}` : "."}`,
    /** The reader picker names a reader that can't run yet. */
    needsKey: (label: string) => `${label} — needs a key`,
    notSetUp: (label: string) => `${label} — not set up`,
    changedFor: (name: string) => `Voice changed to ${name} for this reader.`,
    changedForBook: (name: string) => `Voice changed to ${name} for this book.`,
    /** The book's language has no usable voice, so the page picked another. */
    noneInLanguage: (language: string, name: string) => `No ${language} voices here; picked ${name}.`,
    loadFailed: "The voices couldn't be loaded. Try again later.",
    loading: "Loading voices...",
    none: "No voices are ready for this reader.",
    noneOwnOnly: (reader: string, canChange: boolean) =>
      `${reader} can't use the built-in voices. Make your own voice below${canChange ? ", or change the reader" : ""}.`,
    female: "Female",
    male: "Male",
    sample: (name: string) => `Hear a sample of ${name}`,
    stopSample: (name: string) => `Stop the sample of ${name}`,
    /** Beside a voice card whose sample didn't play. */
    sampleFailed: "Couldn't play this sample.",
    cantUse: (name: string, reason: string) => `${name}: ${reason}`,
    yourVoicesTab: "Your voices",
    renameField: (name: string) => `New name for ${name}`,
    rename: "Rename",
    remove: "Delete",
    removeSure: "Delete for good?",
    make: "Make your own voice",
    makeHeading: "Make your own voice",
    record: "Record",
    upload: "Upload",
    describe: "Describe",
    script: "Read this aloud, naturally, for 10 to 30 seconds:",
    scriptText:
      "The sun was setting over the harbour, and the last boats came in slowly. A cool wind carried the smell of salt and wood smoke, and somewhere a bell rang twice. Nobody was in a hurry; the evening belonged to anyone who wanted to listen.",
    noRecording: "Recording isn't available in this browser. Use Upload instead.",
    startRecording: "Start recording",
    stopRecording: "Stop recording",
    recording: (s: number) => `Recording: ${s} seconds`,
    tooShort: "Keep going for at least 10 seconds.",
    micRefused: "The microphone wasn't allowed. Allow it in your browser's settings, or use Upload instead.",
    recordAgain: "Record again",
    gotIt: (s: number) => `Got it: ${s} seconds.`,
    uploadNeeds: "10 to 30 seconds of one person speaking. WAV, MP3, M4A, OGG or FLAC.",
    transcriptNeeded: "What's said in the recording",
    transcriptWhy: "This studio can't listen to recordings, so type what's said in it.",
    needTranscript: "type what's said in the recording",
    chooseAudio: "Choose a recording",
    chosenFile: (name: string) => `Chosen: ${name}`,
    transcript: "What's said in the recording (optional)",
    needRecord: "make a recording",
    needUpload: "choose a recording",
    needName: "add a name",
    needConsent: "tick the consent box",
    needDescription: "describe the voice",
    needAgree: "tick to agree to the price",
    dropAudio: "Drop a recording here, or choose a file.",
    badAudio: "This file type can't be read. Use WAV, MP3, M4A, OGG or FLAC.",
    name: "Name",
    gender: "Gender (optional)",
    language: "Language",
    consent: "This is my voice, or the voice of someone who agreed to this",
    add: "Add this voice",
    cancel: "Cancel",
    adding: "Adding your voice...",
    languages: {
      en: "English", de: "German", es: "Spanish", fr: "French", it: "Italian", ja: "Japanese", ko: "Korean",
      nl: "Dutch", ru: "Russian", zh: "Chinese",
    } as Record<string, string>,
    description: "Describe the voice",
    checkPrice: "Check the price",
    price: (usd: number) => `About $${usd.toFixed(2)}`,
    priceUnknown: "The price can't be known in advance.",
    confirmCost: "I agree to pay this",
    makeVoices: "Make the voices",
    waiting: "Waiting for your turn...",
    making: "Making the voices...",
    takes: "Pick the voice you like",
    take: (n: number) => `Voice ${n}`,
    keepName: "Name for this voice",
    keep: "Keep this voice",
    another: "Describe another voice",
  },
  pron: {
    raw: "Pronunciation text",
    rawHint: "One word per line, written as word = say it like.",
  },
  words: {
    heading: "Words to check",
    headingCount: (n: number) => `Words to check · ${n}`,
    intro: "Names the reader might say wrong. Tap ▶ to hear one. If it sounds wrong, type it the way it sounds, then tap ▶ again.",
    count: (n: number) => `${n}×`,
    hear: (word: string) => `Hear ${word} as written`,
    hearMine: (word: string) => `Hear ${word} your way`,
    stop: (word: string) => `Stop ${word}`,
    sayLabel: (word: string) => `Say ${word} like`,
    sayPlaceholder: "e.g. Persefonee",
    capsNote: "Capitals may be read as letters. Try lower case, e.g. Persefonee.",
    sayFirst: "Type how to say it first.",
    saved: "Saved.",
    allBooks: "Used for all your books.",
    making: "Making…",
    waitFragment: (s: number) => `Waiting for the reader, about ${s} s.`,
    waitLoading: (s: number) => `Getting the reader ready, about ${s} s.`,
    waitOther: (m: number) => `Ready after the current book, about ${m} min.`,
    waitOtherUnknown: "Ready after the current book.",
    waitLine: (s: number) => `Other clips first, about ${s} s.`,
    failed: "Couldn't say this word. Try again.",
    tooMany: "That's a lot of clips. Try again in a minute.",
    paidNote: (reader: string, usd: number) => (usd < 0.01
      ? `Each clip with ${reader} costs under 1¢.`
      : `Each clip with ${reader} costs about $${usd.toFixed(2)}.`),
    none: "No unusual names found. Add any word the reader should say differently.",
    add: "Add a word",
    addButton: "Add",
    showAll: (n: number) => `Show all ${n}`,
    asText: "Edit as text",
    download: "Download my words",
    load: "Load words…",
    loaded: (r: { added: number; replaced: number; kept: number; refused: unknown[] }) => `Words loaded: ${[
      `${r.added} added`,
      ...(r.replaced ? [`${r.replaced} replaced`] : []),
      ...(r.kept ? [`${r.kept} kept as you had them`] : []),
      ...(r.refused.length ? [`${r.refused.length} couldn't be read`] : []),
    ].join(", ")}.`,
    refusedRow: (row: number, word: string, reason: string) => `${word || `Row ${row}`}: ${reason}`,
    replaceKept: (n: number) => (n === 1 ? "Use the file's way for that word" : `Use the file's way for those ${n} words`),
    loadFailed: "Couldn't load that file.",
  },
  make: {
    heading: "Make it",
    noBook: "Choose a book first.",
    noChaptersChosen: "No chapters chosen",
    chapters: (n: number) => (n === 1 ? "1 chapter" : `${n} chapters`),
    about: (seconds: number) => {
      const minutes = Math.max(1, Math.round(seconds / 60));
      if (minutes < 60) return `about ${minutes} min long`;
      const rest = minutes % 60;
      return `about ${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""} long`;
    },
    free: "free",
    readBy: (voice: string) => `read by ${voice}`,
    cost: (usd: number) => `about $${usd.toFixed(2)}`,
    priceUnknown: "price unknown",
    checking: "Checking...",
    checkFailed: "The checks couldn't run. Please try again.",
    preview: "Preview a minute",
    render: "Make the audiobook",
    done: "Done. It's in Your audiobooks below.",
    makeAgain: "Make it again",
    keepsGoing: "You can close this page; it keeps going.",
    chapterOf: (n: number, of: number) => `Chapter ${n} of ${of}`,
    tabTitle: (percent: number | null, label: string) => (percent === null ? `Making ${label} · Folivox` : `${percent}% · ${label} · Folivox`),
    /** The tick's words name what each paid action costs; undefined: not known yet, null: no price published. */
    confirmCost: (preview: number | null | undefined, render: number | null | undefined) => {
      const price = (usd: number | null) => (usd === null ? "an unknown amount" : `about $${usd.toFixed(2)}`);
      const parts = [
        ...(preview !== undefined && preview !== 0 ? [`${price(preview)} to preview`] : []), // a free preview isn't paid
        ...(render !== undefined ? [`${price(render)} for the audiobook`] : []),
      ];
      return parts.length ? `I agree to pay ${parts.join(" · ")}` : "I agree to pay what this costs";
    },
    problems: "Before you start",
    note: "Note:",
    fixes: {
      pick_all_chapters: "Pick all chapters",
      pick_engine: "Change the reader",
      pick_voice: "Pick a voice",
      confirm_cost: "Agree to the cost",
      raise_cap: "Raise the spending cap",
      open_classic_keys: "Open the classic studio",
      open_classic: "Open the classic studio",
      check_again: "Check again",
    },
    /** The More options button, naming what this reader shows there: "More options: speed, spending cap". */
    more: (parts: string[]) => (parts.length ? `More options: ${parts.join(", ")}` : "More options"),
    moreParts: { speed: "speed", cap: "spending cap" },
    speed: "Speed",
    speeds: { "0.8": "Slower", "0.9": "A little slower", "1": "Normal", "1.1": "A little faster", "1.2": "Faster" } as Record<string, string>,
    quality: "Check every sentence and redo unclear ones",
    mp3: "MP3 per chapter",
    cap: "Spending cap in dollars",
    previewHeading: "Preview",
    previewOf: (voice: string, engine: string) => `Preview with ${voice}, read by ${engine}`,
    previewMaking: "Making the preview...",
    previewGone: "This preview is no longer there. Make another.",
    playPreview: (voice: string) => `Play the preview with ${voice}`,
    stopPreview: (voice: string) => `Stop the preview with ${voice}`,
    clipFailed: "This clip couldn't be played.",
    audiobooks: "Your audiobooks",
    waiting: "Waiting",
    making: (percent: number | null) => (percent === null ? "Making..." : `Making: ${percent}%`),
    ready: "Ready",
    failed: "Failed",
    /** The pill of a stopped row, no full stop. */
    stopped: "Stopped",
    /** The player's own line when a preview was stopped: a sentence. */
    stoppedLine: "Stopped.",
    cancel: (label: string) => `Cancel ${label}`,
    cancelText: "Cancel",
    download: (label: string, mp3: boolean) => (mp3 ? `Download (MP3 files): ${label}` : `Download ${label}`),
    downloadText: "Download",
    downloadMp3Text: "Download (MP3 files)",
    again: (label: string) => `Try again: ${label}`,
    againText: "Try again",
    /** A paid audiobook asks before it is made again; null: no price published. */
    againAsk: (usd: number | null) =>
      usd === null ? "The cost of this isn't known. Make it again?" : `This costs about $${usd.toFixed(2)}. Make it again?`,
    againYes: "Make it again",
    againNo: "Cancel",
    remove: (label: string) => `Remove ${label}`,
    removeText: "Remove",
    empty: "Finished audiobooks appear here.",
    fileGone: "File no longer available",
    moreText: "More",
    moreFor: (label: string) => `More for ${label}`,
    removed: (label: string) => `Removed ${label}.`,
    undo: "Undo",
    undoFor: (label: string) => `Undo removing ${label}`,
    announce: {
      started: (label: string) => `Making ${label}.`,
      ready: (label: string) => `${label} is ready.`,
      failed: (label: string) => `${label} couldn't be made.`,
      stopped: (label: string) => `${label} was stopped.`,
    },
    downloadStarted: "Download started",
    phoneHint: "Saves an .m4b; open it in Apple Books or any audiobook app.",
    /** When a job was made (`created`: seconds since 1970): "today 20:41", "28 Nov, 09:05", "3 Jan 2025, 09:05". */
    madeAt: (created: number, now: number = Date.now()) => {
      const d = new Date(created * 1000);
      const today = new Date(now);
      const time = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      if (d.toDateString() === today.toDateString()) return `today ${time}`;
      return `${day(d, today)}, ${time}`;
    },
  },
  scheme: { system: "System", light: "Light", dark: "Dark" },
  step: {
    change: "Change",
    next: "Next",
    /** Make it's folded button, which goes on rather than back: "Make it: 2 chapters. Next". */
    onward: (title: string, summary: string) => (summary ? `${title}: ${summary}. Next` : `${title}. Next`),
    /** A folded step's button: "Your book: The Lighthouse Apprentice · 4 chapters · English. Change". */
    reopen: (title: string, summary: string) => (summary ? `${title}: ${summary}. Change` : `${title}. Change`),
  },
  menu: { label: "Menu", appearance: "Appearance", classic: "Classic studio" },
};