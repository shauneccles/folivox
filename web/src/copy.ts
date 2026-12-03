// Every word the page shows lives here, so a translation can replace this file later.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A day (`d`), with its year only when it isn't this year's: "28 Nov", "3 Jan 2025". */
function day(d: Date, today: Date): string {
  const year = d.getFullYear() === today.getFullYear() ? "" : ` ${d.getFullYear()}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${year}`;
}

/** 1st, 2nd, 3rd, 4th … 11th, 12th, 13th, 21st. */
function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  const end = teen ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${end}`;
}

/** "1 audiobook", "2 audiobooks". */
function audiobooks(n: number): string {
  return n === 1 ? "1 audiobook" : `${n} audiobooks`;
}

/** A model's short name for a sentence ("Claude"); a model id that is no name ("gemma4:31b-it-qat") reads as the
 *  book's model. */
export function modelName(label: string): string {
  const first = label.split(" ")[0] ?? "";
  return /^[A-Z][A-Za-z]+$/.test(first) ? first : "The book's model";
}

/** Whole cents, from dollars that carry float dust (0.07 * 100 is 7.000000000000001). */
const cents = (usd: number) => Math.round(usd * 1e6) / 1e4;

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

/** A sentence that starts with a reader's name: "this reader" becomes "This reader". */
function upper(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export const copy = {
  title: "Folivox",
  tagline: "Turn a book into an audiobook.",
  ended: "Your access has ended. Ask for a new link.",
  ownerOnly: "This page is for the studio's owner.",
  loading: "Loading...",
  somethingWentWrong: "Something went wrong. Please try again.",
  failure: {
    details: "Details",
    /** Why a job failed, by the server's cause code (folivox.ui.plain.CAUSES), for the guest and the owner alike; the
     *  owner reads the raw text under Details (review I5). */
    causes: {
      stopped: "Stopped.",
      native_missing: "This reader's fast engine isn't installed on the studio's computer.",
      out_of_memory: "The studio's computer ran out of memory. Try again later, or with fewer chapters.",
      no_key: "The online service didn't accept the studio's key.",
      busy: "The online service is busy or out of credit. Try again later.",
      failed: "Something went wrong while making this.",
    } as Record<string, string>,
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
    all: "All books",
    whose: "Whose books",
    everyone: "Everyone",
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
    /** The owner's reader line, by the model's name. */
    reader: (label: string) => `Reader: ${label}`,
    readerField: "Reader",
    /** The owner's note under CosyVoice 3, which the studio runs with f16 weights (the owner's choice, 2026-12-01). */
    cosyvoiceWeights: "q8_0 weights: about 14% faster and 0.8 GB less of the graphics card's memory, with a slightly different voice.",
    /** A guest's note under a reader whose licence they accept (owner decision 2026-12-02), by licence. Fish S2's
     *  licence is non-commercial; Drama 3's allows some commercial use, but books made here are for personal use. */
    personalUse: (licence: string) =>
      licence === "fish-research" ? "Books made with this reader are for personal, non-commercial use." : "Books made with this reader are for personal use.",
    librivox: "The built-in voices are LibriVox readers.",
    yours: "Your voices",
    studioVoices: "The studio's voices",
    others: "Voices",
    more: "Voices in other languages…",
    noBook: "Choose a book first.",
    /** The voices a reader can't use, said once: "2 voices can't be used with this reader: <why>". */
    cantUseCount: (n: number, reason: string | null) =>
      `${n} ${n === 1 ? "voice" : "voices"} can't be used with this reader${reason ? `: ${reason}` : "."}`,
    /** The owner's reader picker: where a reader runs and what it costs, after its name. */
    where: (label: string, local: boolean) => (local ? `${label} — free, on the studio's computer` : `${label} — paid`),
    /** The owner's reader picker names a reader that can't run yet. */
    needsKey: (label: string) => `${label} — needs a key`,
    notSetUp: (label: string) => `${label} — not set up`,
    changedFor: (name: string) => `Voice changed to ${name} for this reader.`,
    changedForBook: (name: string) => `Voice changed to ${name} for this book.`,
    /** The book's language has no usable voice, so the page picked another. */
    noneInLanguage: (language: string, name: string) => `No ${language} voices here; picked ${name}.`,
    loadFailed: "The voices couldn't be loaded. Try again later.",
    loading: "Loading voices...",
    none: "No voices are ready for this reader.",
    /** `reader` as readerInSentence gives it: a guest's is "this reader". The button after it offers the other
     *  reader, in its own words (one wording, re-check of batch 1). */
    noneOwnOnly: (reader: string) => `${upper(reader)} can't use the built-in voices. Make your own voice below.`,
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
    overAllowance: (left: number) => `This would go over what you have left (${amount(left)}).`,
    heldBy: (name: string) => `${name}'s voice`,
    languages: {
      en: "English", de: "German", es: "Spanish", fr: "French", it: "Italian", ja: "Japanese", ko: "Korean",
      nl: "Dutch", ru: "Russian", zh: "Chinese",
    } as Record<string, string>,
    description: "Describe the voice",
    checkPrice: "Check the price",
    price: (usd: number) => `About ${price(usd)}`,
    priceUnknown: "The price can't be known in advance.",
    left: (usd: number) => `${amount(usd)} left`,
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
  /** A guest's reader, by what it is good at (reader choice, owner decision 2026-12-03): a model's name only under
   *  Details. The owner's pickers keep the names. */
  readers: {
    trait: {
      voxcpm2: "Closest to the chosen voice",
      cosyvoice3: "Clear and steady",
      "fish-s2": "Most natural",
      "fish-drama3": "Most expressive (slower)",
      // the online readers a guest may be allowed (owner decision 2026-12-03: compared with their cost)
      openai: "Quick online voices",
      gemini: "Expressive online voices",
      elevenlabs: "Lifelike online voices",
      cartesia: "Fast online voices",
      fish: "Natural online voices",
    } as Record<string, string>,
    /** Under a reader, for a guest's card and the owner's choice alike (one table, review M2). */
    about: {
      voxcpm2: "Sounds the most like the voice you picked.",
      cosyvoice3: "An even, careful reading.",
      "fish-s2": "Reads like a person telling the story.",
      "fish-drama3": "Acts out the dialogue. Takes longer to make.",
    } as Record<string, string>,
    /** Why the studio picked it, after "Picked for you: ". */
    why: {
      voxcpm2: "closest to the voice you chose",
      cosyvoice3: "a steady reader for this book's language",
      "fish-s2": "it reads like a person telling the story",
      "fish-drama3": "it acts out the dialogue",
    } as Record<string, string>,
    dialogue: "good with lots of dialogue",
    /** How a guest's sentence names a reader: a trait is a label, not a name (review I2). */
    thisReader: "this reader",
    /** A guest's reader that has no trait: where it runs. */
    local: "The studio's reader",
    online: "An online reader",
    /** An online reader's card: it costs money, so its sample is made only when asked, in one of its own voices. */
    costs: "Online, costs money. It reads in its own voices.",
    hear: (trait: string) => `Hear a sample of ${trait}`,
    hearText: "Hear a sample",
    someReady: (n: number, of: number) => `${n} of ${of} ready. Press play to listen.`,
    picked: (why: string) => `Picked for you: ${why}.`,
    reader: (trait: string) => `Reader: ${trait}`,
    tryAnother: "Try another reader",
    panel: "Readers to compare",
    /** Over the cards; with an online card among them, which reads in its own voices, it says so. */
    panelIntro: (online: boolean) =>
      `Each reader reads this line from your book in the voice you chose${online ? " (online readers use their own voices)" : ""}:`,
    making: (n: number, of: number) => `Making ${n} of ${of}…`,
    allReady: "All ready. Press play to listen.",
    makingOne: "Making…",
    play: (trait: string) => `Play ${trait}`,
    stop: (trait: string) => `Stop ${trait}`,
    use: "Use this reader",
    inUse: "In use",
    termsFirst: "Accept its terms to hear it.",
    readTerms: "Read the terms",
    tryAgain: "Try again",
    failed: "Couldn't make this one.",
    details: "Details",
    model: (trait: string, name: string) => `${trait}: ${name}`,
    close: "Close",
  },
  /** The recording check: when a voice is made, its proposals later, and the owner's Voice check page. */
  check: {
    words: "Words",
    sound: "Sound",
    likeness: "Sounds like you",
    likenessThem: "Sounds like them",
    checked: "checked",
    listening: "listening…",
    measuring: "checking…",
    wordsScript: "You read the script word for word.",
    wordsTyped: "What you typed matches what we heard.",
    toLookAt: (n: number) => `${n} to look at`,
    differ: (n: number) => `What you typed and what we heard differ in ${n} ${n === 1 ? "place" : "places"}. Choose for each.`,
    differScript: (n: number) => `What you said differs from the script in ${n} ${n === 1 ? "place" : "places"}.`,
    saidWhere: (heard: string, typed: string) =>
      heard && typed ? `You said “${heard}” where the script says “${typed}”.`
      : heard ? `You said “${heard}”, which isn't in the script.` : `The script's “${typed}” wasn't heard.`,
    useHeard: "Use what we heard",
    use: (w: string) => `Use “${w}”`,
    keep: (w: string) => `Keep “${w}”`,
    add: (w: string) => `Add “${w}”`,
    takeOut: (w: string) => `Take out “${w}”`,
    leaveOut: "Leave it out",
    extra: "We heard a word you didn't type.",
    missing: "We didn't hear this word.",
    notChecked: "not checked",
    noListen: "This studio can't listen to recordings, so check that your words match what you said.",
    fromRecording: "from the recording",
    heardWords: (t: string) => `We heard: “${t}”. These words go with the voice unless you type your own.`,
    changedWords: "You changed the words after the check.",
    clean: "clean",
    cleanText: "Clean and clear.",
    soundUnknown: "We couldn't find speech in it to measure.",
    couldBeCleaner: "could be cleaner",
    soundRed: { snr_db: "too noisy", c50_db: "too much echo", clipped: "too loud", level_spread_db: "uneven", lead_s: "a long silence", trail_s: "a long silence" } as Record<string, string>,
    soundWhat: {
      snr_db: "There's background noise", c50_db: "There's a lot of echo", clipped: "Parts of it are so loud they crackle",
      level_spread_db: "The level goes up and down", lead_s: "There's a long silence at the start", trail_s: "There's a long silence at the end",
    } as Record<string, string>,
    copied: ", and the voice will copy it into every sentence.",
    tips: {
      snr_db: "A quiet room helps: close the window, and turn off fans and music.",
      c50_db: "A small room with soft things in it helps: curtains, a sofa, a wardrobe of clothes.",
      clipped: "Hold the microphone a little further away, or speak a little softer.",
      level_spread_db: "Keep the same distance from the microphone all the way through.",
      lead_s: "Start speaking soon after you press record.",
      trail_s: "Stop recording soon after you finish.",
    } as Record<string, string>,
    recordAgain: "Record again",
    uploadAnother: "Upload another file",
    addAnyway: "You can still add it as it is.",
    likeText: "Test lines made from it sound like you.",
    littleUnlike: "a little unlike you",
    littleUnlikeText: "Test lines made from it sound a little unlike your recording.",
    partBetter: "Test lines made from the whole file sound less like you than from the part below.",
    unlike: "unlike you",
    unlikeText: "Test lines made from it don't sound much like your recording. A clearer recording usually helps.",
    trying: "trying two test lines, about 20 s",
    carryOn: "You can carry on below while it runs.",
    afterBook: "after the current book",
    afterBookText: (min: number | null) =>
      `The studio is busy making a book. The test lines will run after it${min ? `, about ${min} min` : ""}. Add the voice now; the result appears in Your voices.`,
    couldntRun: "The check couldn't run. You can add the voice as it is, or try again.",
    checkAgain: "Check again",
    clearest: "The clearest part",
    fileIs: (s: number) => `Your file is ${s} s. A voice uses 6 to 16 s, so we suggest this part.`,
    hearPart: "Hear this part",
    hearPartLabel: "Hear the suggested part",
    stopPart: "Stop the suggested part",
    usePart: "Use this part",
    useFirst: "Use the first 16 s",
    difference: "Hear the difference",
    withChoices: "With your choices",
    withChoicesLabel: "A test line with your choices",
    asWas: "As it was",
    asWasLabel: "A test line as it was",
    stopLine: "Stop the test line",
    makingLine: "Making the test line…",
    lineFailed: "The test line couldn't be made.",
    // a proposal for a voice already made
    note: (name: string, found: string[]) => `${name} could sound more like you: the studio found ${found.join(" and ")}.`,
    foundPart: "a clearer part of the recording",
    foundWord: "a word to fix",
    foundWords: "words to fix",
    lookAt: "Look at it",
    noteShort: (name: string) => `${name} could sound more like you.`,
    sheetTitle: (name: string) => `A better recording for ${name}`,
    nothingChanges: "Nothing changes unless you say so.",
    yourWords: "Your words:",
    partInstead: (from: string, to: string, whole: number, why: string | null) =>
      `Use ${from} – ${to} instead of the whole ${whole} s${why ? `: ${why}` : "."}`,
    why: { snr_db: "less background noise", c50_db: "less room echo", clipped: "no crackle", level_spread_db: "a steadier level", lead_s: "less silence", trail_s: "less silence" } as Record<string, string>,
    asNow: "As it is now",
    asNowLabel: "Test line, as it is now",
    withChange: "With the change",
    withChangeLabel: "Test line, with the change",
    useBetter: "Use the better one",
    keepMine: "Keep mine",
    close: "Close",
    nowBetter: (name: string) => `${name} now uses the better recording.`,
    // making books again (wave 2, Q8: the person decides alone)
    // "audiobooks" are what is made, "books" what they are made from (review M9)
    remakeAsk: (name: string) => `Make your audiobooks again with the better ${name}?`,
    remakeFree: (n: number, time: string) =>
      `${audiobooks(n)} · about ${time} on the studio's graphics card · free. They wait behind other work in the queue; the ones you have stay until the new ones are ready.`,
    remakePaid: (n: number, usd: number, left: number | null) =>
      `${audiobooks(n)} ${n === 1 ? "costs" : "cost"} about ${price(usd)} from your allowance${left === null ? "" : ` (${amount(left)} left)`}. They wait behind other work in the queue; the ones you have stay until the new ones are ready.`,
    remakeUnknown: (n: number) => `${audiobooks(n)}. The price can't be known in advance.`,
    agree: (usd: number) => `I agree to pay about ${price(usd)}`,
    agreeUnknown: "I agree to pay what it costs",
    makeAgain: "Make them again",
    notNow: "Not now",
    queued: (n: number, place: number) =>
      `Queued: ${audiobooks(n)}, ${ordinal(place)} in line. Follow ${n === 1 ? "it" : "them"} in Your audiobooks.`,
    time: (s: number) => {
      const m = Math.max(1, Math.round(s / 60));
      return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
    },
    // the owner's page
    page: "Voice check",
    checkAll: "Check every voice again",
    when: (unix: number, now: Date = new Date()) => {
      const d = new Date(unix * 1000);
      const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      return d.toDateString() === now.toDateString() ? `today ${hm}` : `${day(d, now)} ${hm}`;
    },
    lastChecked: (when: string) => `Last checked ${when}.`,
    neverChecked: "No voice has been checked yet.",
    pageWhy: "People see proposals for their own voices and decide, and start making their own books again; you see where each one stands.",
    noVoices: "Nobody has recorded a voice yet.",
    voicesChecked: "Voices checked",
    queuedAudit: (n: number) => (n === 0 ? "Every voice is checked already." : `Checking ${n} ${n === 1 ? "voice" : "voices"}.`),
    waitingFor: (name: string) => `A proposal is waiting for ${name}`,
    remaking: (n: number, place: number | null) =>
      `Accepted the better recording · making ${audiobooks(n)} again${place ? `, ${ordinal(place)} in line` : ""}`,
    nothing: "Nothing to change",
    checking: "Being checked",
    notYet: "Not checked yet",
    failed: "The check couldn't run",
    you: "You",
    pills: { remaking: "Re-making", waiting: "Waiting", checking: "Checking", good: "Good", none: "Not checked", failed: "Couldn't check" },
  },
  pron: {
    raw: "Pronunciation text",
    rawHint: "One word per line, written as word = say it like.",
  },
  words: {
    heading: "Words to check",
    headingCount: (n: number) => `Words to check · ${n}`,
    intro: "Names the reader might say wrong. Tap a name to hear it in the book and choose how it sounds, or type it the way it sounds and tap ▶.",
    count: (n: number) => `${n}×`,
    hear: (word: string) => `Hear ${word} as written`,
    hearMine: (word: string) => `Hear ${word} your way`,
    stop: (word: string) => `Stop ${word}`,
    sayLabel: (word: string) => `Say ${word} like`,
    sayPlaceholder: "e.g. zah-rah-thoos-trah",
    /** A word set by how it sounds, with no respelling to show. */
    setBySound: "(set by sound)",
    capsNote: "Capitals may be read as letters. Try lower case, e.g. zah-rah-thoos-trah.",
    sayFirst: "Type how to say it first.",
    saved: "Saved.",
    allBooks: "Used for all your books.",
    /** The owner saving a word on someone else's book: it goes on that person's list. */
    savedFor: (name: string) => `Used for all of ${name}'s books.`,
    making: "Making…",
    waitFragment: (s: number) => `Waiting for the reader, about ${s} s.`,
    waitLoading: (s: number) => `Getting the reader ready, about ${s} s.`,
    waitOther: (m: number) => `Ready after the current book, about ${m} min.`,
    waitOtherUnknown: "Ready after the current book.",
    waitLine: (s: number) => `Other clips first, about ${s} s.`,
    failed: "Couldn't say this word. Try again.",
    tooMany: "That's a lot of clips. Try again in a few minutes.",
    paidNote: (reader: string, usd: number) => (usd < 0.01
      ? `Each clip with ${reader} costs under $0.01 from your allowance.`
      : `Each clip with ${reader} costs about ${price(usd)} from your allowance.`),
    none: "No unusual names found. Add any word the reader should say differently.",
    add: "Add a word",
    addButton: "Add",
    showAll: (n: number) => `Show all ${n}`,
    asText: "Edit as text",
    download: "Download my words",
    downloadFor: (name: string) => `Download ${name}'s words`,
    load: "Load words…",
    loadFor: (name: string) => `Load words into ${name}'s list`,
    loaded: (r: { added: number; replaced: number; kept: number; refused: unknown[] }) => `Words loaded: ${[
      `${r.added} added`,
      ...(r.replaced ? [`${r.replaced} replaced`] : []),
      ...(r.kept ? [`${r.kept} kept as you had them`] : []),
      ...(r.refused.length ? [`${r.refused.length} couldn't be read`] : []),
    ].join(", ")}.`,
    refusedRow: (row: number, word: string, reason: string) => `${word || `Row ${row}`}: ${reason}`,
    replaceKept: (n: number) => (n === 1 ? "Use the file's way for that word" : `Use the file's way for those ${n} words`),
    loadFailed: "Couldn't load that file.",
    /** The sheet a name opens: the name in the book's own sentences, and choosing how it sounds by ear. */
    inBook: {
      open: (word: string) => `${word}: hear it in the book`,
      heading: "Hear it in the book",
      loading: "Finding it in the book…",
      used: (total: number) => (total === 1 ? "Used once in the book." : `Used ${total} times in the book.`),
      notUsed: "This book doesn't use this word. You can still choose how it sounds.",
      hearSentence: (n: number) => `Hear sentence ${n}`,
      stopSentence: (n: number) => `Stop sentence ${n}`,
      saying: (way: string) => `Playing it as ${way}`,
      moreSentences: (n: number) => (n === 1 ? "Show 1 more sentence" : `Show ${n} more sentences`),
      which: "Which sounds right?",
      whichHelp: "Tap ▶ to hear each in the book, pick the one that sounds right, then Use this.",
      asWritten: "As written",
      yourWay: (say: string) => `Your way now: ${say}`,
      yourTuning: (say: string) => `Your tuning: ${say}`,
      loudOn: (part: string) => `loud on ${part}`,
      hearWay: (way: string) => `Hear it ${way}`,
      stopWay: (way: string) => `Stop ${way}`,
      moreLike: "More like this",
      noMore: "No more like this. Pick another, or Fine-tune it.",
      useThis: "Use this",
      saved: (word: string, way: string) => `Saved. ${word} is said ${way}.`,
      savedWritten: (word: string) => `Saved. ${word} is said as written.`,
      fineTune: "Fine-tune",
      fineTuneHelp: "Tap the part that should be loudest, or change how a part sounds.",
      hearTuning: "Hear your tuning",
      makeLoud: (part: string) => `Make ${part} the loudest part`,
      soundOf: (part: string) => `How ${part} sounds`,
      soundAs: (say: string, asIn: string) => `${say}, as in ${asIn}`,
      close: "Close",
    },
  },
  tones: {
    heading: "Tone tags",
    headingCount: (n: number) => `Tone tags · ${n}`,
    intro: "Tags tell some readers how to say a line: whispered, laughing, with a sigh. Nothing changes until you choose Use. Tap ▶ to hear a line with the tag, or without it.",
    chapter: "Chapter",
    chapterName: (n: number, title: string) => (title ? `${n}. ${title}` : `Chapter ${n}`),
    suggest: "Suggest tags",
    suggesting: "Looking…",
    suggested: (n: number) => (n === 0 ? "No new tags to suggest. Tags you turned down aren't suggested again." : n === 1 ? "1 tag suggested." : `${n} tags suggested.`),
    none: "No tags in this chapter yet. Suggest some, or add your own.",
    stale: "The book's text changed since these tags were made, so they aren't used.",
    rowLabel: (tag: string, word: string) => `${tag} before ${word}`,
    chip: (tag: string) => `Tone: ${tag}`,
    suggestedBy: (why: string) => (why ? `Suggested because of ${why}` : "Suggested"),
    use: "Use",
    notThis: "Not this one",
    remove: "Remove",
    used: (tag: string) => `Using ${tag}.`,
    dismissed: (tag: string) => `${tag} won't be suggested here again.`,
    removed: (tag: string) => `${tag} removed.`,
    /** `reader` as readerInSentence gives it: a guest's is "this reader" (review I2). */
    notUsed: (reader: string) => `Not used by ${reader}: it reads this line plain.`,
    hearWith: (tag: string) => `Hear it with ${tag}`,
    hearWithout: "Hear it without",
    withTag: "With the tag",
    withoutTag: "Without",
    moreFor: (tag: string, word: string) => `More for ${tag} before ${word}`,
    capReached: "Stopped at this chapter's price. The tags found so far are below.",
    stop: "Stop",
    failed: "That didn't work. Try again.",
    suggestModel: (label: string) => `Suggest with ${label}`,
    modelLine: (label: string, price: string, left: string | null) =>
      `${modelName(label)} reads this chapter's lines of speech. About ${price} for this chapter${left ? `, from your allowance (${left} left)` : ""}.`,
    modelLineFree: (label: string) => `${modelName(label)} reads this chapter's lines of speech on this computer. Free.`,
    modelLineUnpriced: (label: string) => `${modelName(label)} reads this chapter's lines of speech. Its price isn't known.`,
    asking: (label: string) => `Asking ${label.split(" ")[0]}…`,
    stopModel: "Stop",
    stopped: "Stopped.",
    suggestedByModel: (label: string, why: string) => `Suggested by ${modelName(label)}: ${why}`,
    suggestedByAModel: (why: string) => `Suggested by the book's model: ${why}`,
    addTag: "Add a tag",
    addHeading: "Add a tag",
    findLine: "1. Find the line",
    searchLabel: "Words from the line",
    searchPlaceholder: "e.g. very sleepy",
    linesLabel: "Lines with those words",
    noLines: "No line in this chapter has those words.",
    pickWord: "2. Tap the word the tag goes before",
    howSound: "3. How should it sound?",
    groups: { said: "How it’s said", sounds: "Sounds" } as Record<string, string>,
    ownWords: "Your own words",
    fishOnly: "Fish S2 Pro only",
    ownPlaceholder: "e.g. speaking slowly, half asleep",
    ownCount: (n: number, max: number) => `${n} / ${max}`,
    noTagsHere: "This reader doesn't act on tone tags. Fish S2 Pro does.",
    /** A guest's words for the two above, with no model's name (reader choice, 2026-12-03). */
    fishOnlyGuest: "Some readers only",
    noTagsHereGuest: "This reader doesn't act on tone tags. Another reader does.",
    hearTag: "Hear it with the tag",
    addThis: (tag: string, word: string) => `Add “${tag}” before “${word}”`,
    addPick: "Add the tag",
    needLine: "Find the line first.",
    needWord: "Tap the word the tag goes before.",
    needTag: "Pick how it should sound.",
    added: (tag: string, word: string) => `Added ${tag} before ${word}.`,
    ownSound: (reader: string, sound: string) => `${upper(reader)} reads this as its own ${sound} sound.`,
    readerNoteCosy: "CosyVoice 3 acts on laugh, sigh, breath and stress on one word. Fish S2 Pro acts on more. Change the reader in Voice to hear the difference.",
    readerNote: (reader: string, tags: string[]) => (tags.length
      ? `${reader} acts on ${tags.length > 1 ? `${tags.slice(0, -1).join(", ")} and ${tags.at(-1)}` : tags[0]}. Fish S2 Pro acts on more. Change the reader in Voice to hear the difference.`
      : `${reader} doesn't act on tone tags. Fish S2 Pro does. Change the reader in Voice to hear the difference.`),
    /** A guest's: the reader is "this reader", never its trait (review I2). */
    readerNoteGuest: (tags: string[]) => (tags.length
      ? `This reader acts on ${tags.length > 1 ? `${tags.slice(0, -1).join(", ")} and ${tags.at(-1)}` : tags[0]}. Another reader acts on more: try another reader in Voice to hear the difference.`
      : "This reader doesn't act on tone tags. Another reader does: try another reader in Voice to hear the difference."),
    suggestedByRules: (why: string) => `Suggested by the rules: “${why.replace(/^“|”$/g, "")}”.`,
  },
  /** Places to listen to after a render (Wave 2, section 4). Guests never read fragment, take, CER or phoneme. */
  listen: {
    rowLine: (n: number) => (n === 1 ? "1 place to listen to before you share it." : `${n} places to listen to before you share it.`),
    rowButton: (n: number) => (n === 1 ? "Listen to 1 place" : `Listen to ${n} places`),
    soFar: (n: number) => (n === 1 ? "1 place to listen to so far" : `${n} places to listen to so far`),
    heading: "Places to listen to",
    of: (i: number, n: number) => `${i} of ${n}`,
    placeOf: (i: number, n: number) => `Place ${i} of ${n}`,
    previous: "Previous place",
    next: "Next place",
    where: (ch: number, min: number) => (min < 1 ? `Chapter ${ch} · at the start` : min === 1 ? `Chapter ${ch} · about 1 minute in` : `Chapter ${ch} · about ${min} minutes in`),
    group: (ch: number, word: string) => `Chapter ${ch}, ${word}`,
    marked: (word: string) => `Marked word: ${word}`,
    name: (word: string, say: string) => `The studio thinks **${word}** may not sound the way you set it (**${say}**). Have a listen. It can be wrong, so trust your ear.`,
    nameAsWritten: (word: string) => `The studio thinks **${word}** may sound odd here. Have a listen. If it's wrong, say it another way below.`,
    nameSet: (word: string) => `The studio thinks **${word}** may not sound the way you set it. Have a listen. It can be wrong, so trust your ear.`,
    word: (heard: string, book: string, tries: number) => `We heard **“${heard}”** where the book says **“${book}”**. The studio tried this part ${tries} times, and this was the closest.`,
    wordUnsure: (tries: number) => `The studio tried this part ${tries} times, and this was the closest. Have a listen.`,
    hear: "Hear this part",
    stop: "Stop this part",
    sayAnother: "If it sounds wrong, say it another way",
    parts: (word: string, n: number) => (n === 1 ? `${word} is read in 1 part of this book.` : `${word} is read in ${n} parts of this book.`),
    soundsRight: "Sounds right",
    again: "Make this part again",
    againQueued: "Making this part again. Follow it in Your audiobooks.",
    againAfter: "This part is made again once the re-make running now ends. Follow it in Your audiobooks.",
    /** `reader` as readerInSentence gives it: the owner's by name, a guest's "this reader" (review I1). */
    againPaid: (usd: number, reader: string) => `Making this part again costs about ${price(usd)} with ${reader}, from your allowance.`,
    againPaidUnknown: (reader: string) => `Making this part again with ${reader} is paid from your allowance. Its price can't be known in advance.`,
    againConfirm: (usd: number | null) => (usd ? `Make it again for ${price(usd)}` : "Make it again, price unknown"),
    notNow: "Not now",
    failedRetake: "Making a part again didn't work, so the book is as it was.",
    stoppedRetake: "Making a part again was stopped, so the book is as it was.",
    failedRemake: (word: string) => `The parts with ${word} couldn't be made again, so the book is as it was.`,
    failedVoice: "Making the book again with the better recording didn't work, so the book is as it was.",
    unpaidRetake: "A part you asked to make again wasn't made: your allowance can't pay for it now.",
    droppedRetake: "A part you asked to make again wasn't made: the studio restarted before it could start.",
    droppedRemake: (word: string) => `The parts with ${word} weren't made again: the studio restarted before they could start.`,
    details: "Details",
    saved: "Saved.",
    done: "Nothing left to listen to.",
    doneShare: "Your audiobook is ready to share.",
    doneButton: "Done",
    loading: "Loading the places to listen to…",
    loadFailed: "Couldn't load the places to listen to. Try again.",
    tryAgain: "Try again",
    gone: "This part's sound is no longer kept. Make it again to hear it.",
    remaking: (i: number, n: number) => (n === 1 ? `Making 1 part again: ${i} of 1` : `Making ${n} parts again: ${i} of ${n}`),
    pill: (n: number) => (n === 1 ? "Listen · 1 place" : `Listen · ${n} places`),
    pillLabel: (word: string, n: number) => (n === 1 ? `Listen to ${word} in 1 place` : `Listen to ${word} in ${n} places`),
    pillLine: (title: string, n: number) => (n === 1
      ? `In ${title}, 1 place may not sound like this. Tap the name, then Listen, to hear it.`
      : `In ${title}, ${n} places may not sound like this. Tap the name, then Listen, to hear them.`),
  },
  /** The automatic re-make's strip (Wave 2, section 4, owner decision Q3). */
  remake: {
    soon: (word: string, n: number) => (n === 1 ? `**Saved.** The 1 part with ${word} will be made again in a moment.` : `**Saved.** The ${n} parts with ${word} will be made again in a moment.`),
    only: "Only those parts. The rest of the book stays as it is.",
    books: (word: string, list: { title: string; parts: number }[]) =>
      `Re-making the parts with ${word} in ${list.length} books: ${list.map((b) => `${b.title} (${b.parts})`).join(", ")}.`,
    running: (word: string, say: string, i: number, n: number) =>
      `The ${n} part${n === 1 ? "" : "s"} with ${word} (${say || "as written"}): ${i} of ${n}. Your download stays the earlier version until this ends.`,
    waiting: (word: string, n: number) => `The ${n} part${n === 1 ? "" : "s"} with ${word}. It starts after the work before it.`,
    pill: "Re-making",
    pillLine: (pos: number) => `Re-making · ${ordinal(pos)} in line`,
    again: (word: string, say: string) => `You changed ${word} again. Re-making with **${say || "it as written"}** instead.`,
    setAside: (n: number) => `The ${n} part${n === 1 ? "" : "s"} made with the earlier way ${n === 1 ? "is" : "are"} set aside; if you go back to it, they are used again at once.`,
    done: (n: number, say: string) => `**${n} part${n === 1 ? "" : "s"} re-made** with ${say || "the word as written"}. The download is the new version.`,
    putBack: "Put back the old way",
    cancelled: (word: string, say: string) => `Stopped. The book is as it was. ${word} stays saved as ${say || "written"}, so the next time this book is made it is used.`,
    failed: (word: string) => `The parts with ${word} couldn't be made again. The book is as it was.`,
    // the word's parts, not the reader: "with Telemachus with this reader" read badly (re-check of batch 1)
    paid: (word: string, n: number, usd: number) => `Re-making the ${n} parts with ${word} costs about ${price(usd)} from your allowance.`,
    paidUnknown: (word: string, n: number) => `Re-making the ${n} parts with ${word} is paid from your allowance. Its price can't be known in advance.`,
    confirm: (usd: number) => `Re-make for ${price(usd)}`,
    confirmUnknown: "Re-make, price unknown",
    finishing: "Finishing a re-make…",
    notNow: "Not now",
    undo: "Undo",
    cancel: "Cancel re-making",
    tryAgain: "Try again",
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
    cost: (usd: number) => `about ${price(usd)}`,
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
      const about = (usd: number | null) => (usd === null ? "an unknown amount" : `about ${price(usd)}`);
      const parts = [
        ...(preview !== undefined && preview !== 0 ? [`${about(preview)} to preview`] : []), // a free preview isn't paid
        ...(render !== undefined ? [`${about(render)} for the audiobook`] : []),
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
      read_terms: "Read the terms",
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
    /** "read by" names a voice everywhere (readBy), so the reader follows a dot (review M8). */
    previewOf: (voice: string, reader: string) => `Preview with ${voice} · ${reader}`,
    previewMaking: "Making the preview...",
    previewGone: "This preview is no longer there. Make another.",
    playPreview: (voice: string) => `Play the preview with ${voice}`,
    stopPreview: (voice: string) => `Stop the preview with ${voice}`,
    clipFailed: "This clip couldn't be played.",
    audiobooks: "Your audiobooks",
    waiting: "Waiting",
    startingSoon: "Starting soon",
    gettingReady: "Next in line. The reader is getting ready.",
    finishing: "Putting the chapters together…",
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
      usd === null ? "The cost of this isn't known. Make it again?" : `This costs about ${price(usd)}. Make it again?`,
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
  scheme: { toDark: "Switch to dark", toLight: "Switch to light", system: "System", light: "Light", dark: "Dark" },
  step: {
    change: "Change",
    next: "Next",
    /** Make it's folded button, which goes on rather than back: "Make it: 2 chapters. Next". */
    onward: (title: string, summary: string) => (summary ? `${title}: ${summary}. Next` : `${title}. Next`),
    /** A folded step's button: "Your book: The Lighthouse Apprentice · 4 chapters · English. Change". */
    reopen: (title: string, summary: string) => (summary ? `${title}: ${summary}. Change` : `${title}. Change`),
  },
  menu: { studio: "Studio", people: "People", queue: "Queue", voices: "Voice check", appearance: "Appearance", classic: "Classic studio" },
  people: {
    orderHeading: "Order the studio picks readers in",
    orderNote: "For guests, the studio picks the first reader here that reads the book in their voice. Fish Drama 3 is picked only for a book with lots of dialogue, once the guest has accepted its terms.",
    moveUp: (name: string) => `Move ${name} up`,
    moveDown: (name: string) => `Move ${name} down`,
    orderSaved: "Saved.",
    name: "Name",
    readers: "Readers",
    canDescribe: "Can describe voices",
    allowance: "Allowance",
    deliver: "Deliver to Audiobookshelf",
    actions: "Actions",
    yes: "Yes",
    no: "No",
    noLimit: "No limit",
    owner: "owner",
    allowanceLine: (usd: number, period: "once" | "month", spent: number) =>
      `${amount(usd)} ${period === "month" ? "a month" : "in all"}, ${amount(spent)} spent`,
    list: "People who can use this studio",
    edit: "Edit",
    editFor: (name: string) => `Edit ${name}`,
    editHeading: (name: string) => `Edit ${name}`,
    newLink: "New link",
    newLinkFor: (name: string) => `New link for ${name}`,
    newLinkNote: "Makes a new one-time link; the old one stops working.",
    allReaders: "All readers",
    /** When someone joined (`created`: seconds since 1970): "Joined 28 Nov", "Joined 3 Jan 2025"; with no date, the
     *  column's name. */
    joined: (created?: number, now: number = Date.now()) =>
      created === undefined ? "Joined" : `Joined ${day(new Date(created * 1000), new Date(now))}`,
    remove: "Remove",
    removeFor: (name: string) => `Remove ${name}`,
    removeHeading: "Remove access",
    removeSure: (name: string) => `${name} loses access now, and their waiting jobs are cancelled.`,
    removeConfirm: (name: string) => `Remove ${name}'s access`,
    removed: (name: string) => `Removed ${name}.`,
    cancel: "Cancel",
    invite: "Invite someone",
    inviteHeading: "Invite someone",
    inviteName: "Name",
    inviteCreate: "Create a link",
    needName: "add a name",
    linkHeading: (name: string) => `Link for ${name}`,
    link: "Link",
    linkNote: "This link works once. Send it to them privately.",
    copy: "Copy",
    /** No count (null) while the list loads. */
    heading: (n: number | null) => (n === null ? "People" : `People · ${n}`),
    /** Said after the name of the person just invited; their row is also tinted. */
    isNew: "(new)",
    copied: "Copied.",
    copiedShort: "Copied",
    send: "Send…",
    shareText: "Your invitation to the Folivox studio",
    guestsCan: "Guests can use this",
    onlyYou: "Only you",
    done: "Done",
    yourVoices: "Your voices",
    yourVoicesNote: "Guests can use the voices you share, on any reader that can read them. They can't change them.",
    kinds: { recorded: "Recorded", designed: "Designed" } as Record<string, string>,
    sharedFor: (name: string) => `Shared with guests: ${name}`,
    noVoices: "You haven't made any voices yet.",
    templateHeading: "New guests start with",
    templateNote: "These settings are used for everyone you invite from now on.",
    editorEngines: "Readers they may use",
    /** After a reader whose licence a guest accepts before their first book with it. */
    withTerms: (label: string) => `${label} (they accept its licence first)`,
    /** An owner-only reader given before the guard: kept on the person, but guests can't make books with it. */
    ownerOnlyKept: (label: string) => `${label} (only you can use it now)`,
    editorVoice: "Voice they start with",
    /** Under the voice: whose voices it lists (review I3, the order picks the reader they start with). */
    editorVoiceNote: "For the first of their readers in the studio's reader order.",
    editorVoicePlaceholder: "No voice chosen",
    editorVoicesLoading: "Loading voices...",
    voiceUnknownCleared: "That voice isn't available with this reader.",
    pickLater: "They'll pick a voice when they start.",
    noAllowance: "With no allowance, they can't use paid readers or describe voices.",
    allowanceBad: "Give the allowance as an amount of dollars, zero or more.",
    refuseEngines: "Pick readers this studio has.",
    refuseAllowance: "Give the allowance as an amount of dollars, zero or more.",
    refusePeriod: "Choose whether the allowance renews each month or not.",
    voiceCleared: (name: string, reason: string) => `${name} was cleared: ${reason}`,
    editorDescribe: "Can describe voices",
    editorAllowance: "Allowance in dollars",
    editorPeriod: "Allowance renews",
    periods: { once: "Never, it is all they get", month: "Every month" } as Record<string, string>,
    editorDeliver: "Deliver their books to Audiobookshelf",
    save: "Save",
    saved: "Saved.",
    empty: "Nobody has been invited yet.",
  },
  /** The licence a guest accepts once before their first book with a reader (Fish S2 Pro, Fish Drama 3). */
  terms: {
    // a guest's sheet: the reader is "this reader", never its trait (review I2)
    heading: "Before your first book with this reader",
    intro: "This reader is made by Fish Audio. You can use it here for free, on their terms.",
    /** What the studio asks, said once at the top of the sheet: what books made here are for, and the licence. */
    check: "Please check you're keeping to this reader's licence.",
    /** The short version, by licence, after the line on what books made here are for; the full text follows and is
     *  what counts. */
    points: {
      "fish-research": [
        "Don't sell them, rent them out or earn money from them in any way.",
        "Use only your own voice, a made-up voice, or the voice of someone who agreed.",
        "Don't use what it makes to train other voice or AI programs.",
      ],
      "fish-community": [
        "Use only your own voice, a made-up voice, or the voice of someone who agreed, and never pretend to be someone else.",
        "Never make sexual content with a child's voice, or with a real person's voice without their consent.",
        "Don't try to remove the hidden mark that shows the sound was made by a computer.",
        "Don't use what it makes to train other voice or AI programs.",
      ],
    } as Record<string, string[]>,
    full: "Read the full licence",
    loading: "Loading the licence...",
    failed: "The licence can't be shown right now.",
    tryAgain: "Try again",
    accept: "I accept",
    notNow: "Not now",
    accepted: (when: string) => `You accepted this licence on ${when}.`,
  },
  queue: {
    heading: "Everyone's jobs",
    empty: "Nothing is waiting or running.",
    cancel: (label: string) => `Cancel ${label}`,
    cancelText: "Cancel",
    remove: (label: string) => `Remove ${label}`,
    removeText: "Remove",
    removeHeading: "Remove these voices?",
    takesLost: "Their takes will be lost.",
    kept: (label: string, min: number) => `${label} is kept ready on the graphics card. It frees itself in ${min} min, or when another reader needs the card.`,
    free: "Free it now",
    freed: "Freed.",
  },
};
