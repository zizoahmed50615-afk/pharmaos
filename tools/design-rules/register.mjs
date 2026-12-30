/**
 * The register markers: the forms that separate Egyptian colloquial Arabic from MSA.
 *
 * Built on the DISCRIMINATING list only, not on a vocabulary sweep. A naive marker
 * list reports sixty sentences and is switched off within a week, which is the
 * failure mode this programme has spent a night finding in other forms. So a marker
 * is here only if it cannot appear in a correct MSA sentence.
 *
 * THE RULE (packages/ui/src/register.md): one register across the product, MSA.
 *
 * WHY THERE IS NO \b IN ANY PATTERN: JavaScript's word boundary is defined on
 * [A-Za-z0-9_], so \b never matches next to an Arabic letter. Every marker is
 * anchored with an explicit Arabic-letter class instead.
 */

const AR = '\\p{L}';

/** A marker that is wrong in every position: the particle or word itself. */
export const WORD_MARKERS = [
  ['مش', 'the Egyptian negation, where MSA says لا or ليس'],
  ['مفيش', 'there is no, where MSA says لا يوجد'],
  ['ده', 'this, where MSA says هذا'],
  ['دي', 'this (feminine), where MSA says هذه'],
  ['دول', 'these, where MSA says هؤلاء'],
  ['اللي', 'the relative pronoun, where MSA says الذي or التي'],
  ['كده', 'thus, where MSA says كذلك or بهذه الطريقة'],
  ['كدا', 'thus (variant spelling)'],
  ['خلاص', 'done/already, where MSA says انتهى or بالفعل'],
  ['أوي', 'very, where MSA says جدًا'],
  ['لسه', 'still/not yet, where MSA says ما زال'],
  ['بتاع', 'of/belonging to, where MSA says الخاص بـ'],
  ['بتاعت', 'of/belonging to (feminine)'],
  ['عشان', 'because/for, where MSA says لأن or من أجل'],
  ['دلوقتي', 'now, where MSA says الآن'],
  ['برضه', 'also/anyway, where MSA says أيضًا'],
  ['تاني', 'again or second, where MSA says مرة أخرى or ثانٍ'],
  ['كمان', 'also, where MSA says أيضًا'],
  ['طب', 'well/then (discourse particle)'],
  // THE INTERROGATIVES AND THE EVERYDAY NOUNS, added 30 Dec 2026 after the detector was shown to be
  // narrower than the language it judges: audit.subtitle read «كل عملية مسجّلة: مين عملها، وإمتى، وعلى
  // إيه، وبكام.» - four Egyptian forms in one sentence - and findRegisterHits returned []. A list that
  // misses the question words is green over the screen that asks the questions.
  ['مين', 'who, where MSA says من'],
  ['إمتى', 'when, where MSA says متى'],
  ['إيه', 'what, where MSA says ماذا or ما'],
  ['بكام', 'for how much, where MSA says بكم'],
  ['ليه', 'why, where MSA says لماذا or له'],
  ['حاجة', 'thing, where MSA says شيء'],
];

/**
 * A prefix that is only Egyptian when it is attached to a verb. The stem list is
 * the whitelist of MSA words that begin with the same letters, so a marker fires
 * on a verb form and never on a noun that happens to start the same way.
 */
export const PREFIX_MARKERS = [
  {
    prefix: 'بي',
    what: 'the Egyptian imperfect prefix (بيتسجل, بيقدر)',
    notThese: [
      'بيان',
      'بيانات',
      'بيضاء',
      'بيض',
      'بيع',
      'بين',
      'بيئة',
      'بيعة',
      'بيد',
      'بير',
      'بيت',
      'بينما',
    ],
  },
  {
    prefix: 'هي',
    what: 'the Egyptian future prefix (هيتسجل, هيعمل)',
    notThese: ['هيئة', 'هيكل', 'هيمنة', 'هيّأ', 'هي', 'هيا'],
  },
];

const letter = (ch) =>
  new RegExp(`^[${AR}]$`, 'u').test(ch) || /[\u064B-\u0652\u0670\u0640]/.test(ch);

/** True when the characters on either side are not Arabic letters. */
function atWordStart(text, i) {
  if (i === 0) return true;
  return !letter(text[i - 1]);
}

function atWordEnd(text, i) {
  if (i >= text.length) return true;
  return !letter(text[i]);
}

/** A word and the same word with an Arabic pronoun suffix removed. */
const SUFFIXES = ['ها', 'هم', 'هما', 'هن', 'نا', 'ه', 'ك', 'ي'];
function stems(word) {
  const out = [word];
  for (const s of SUFFIXES) {
    if (word.endsWith(s) && word.length > s.length + 1) out.push(word.slice(0, -s.length));
  }
  return out;
}

/** Read the whole Arabic word that starts at i. */
function wordAt(text, i) {
  let j = i;
  while (j < text.length && /[\p{L}\u064B-\u0652\u0670\u0640]/u.test(text[j])) j += 1;
  return { word: text.slice(i, j), end: j };
}

/**
 * Every register hit in one Arabic string.
 * Returns [{ index, marker, what, word }].
 */
export function findRegisterHits(text) {
  const hits = [];
  for (const [marker, what] of WORD_MARKERS) {
    let from = 0;
    for (;;) {
      const i = text.indexOf(marker, from);
      if (i === -1) break;
      from = i + marker.length;
      if (!atWordStart(text, i)) continue;
      if (!atWordEnd(text, i + marker.length)) continue;
      hits.push({ index: i, marker, what, word: marker });
    }
  }
  for (const { prefix, what, notThese } of PREFIX_MARKERS) {
    let from = 0;
    for (;;) {
      const i = text.indexOf(prefix, from);
      if (i === -1) break;
      from = i + prefix.length;
      if (!atWordStart(text, i)) continue;
      const { word } = wordAt(text, i);
      // A prefix marker needs a verb-like length: the prefix plus at least two
      // letters, and it must not be one of the MSA words that start the same way.
      if (word.length < prefix.length + 2) continue;
      if (stems(word).some((stem) => notThese.includes(stem))) continue;
      hits.push({ index: i, marker: prefix, what, word });
    }
  }
  hits.sort((a, b) => a.index - b.index);
  return hits;
}

/**
 * Self-test, both directions. Each case is [string, expected marker or null].
 * A detector that only proves it fires is a detector nobody has tried to defeat.
 */
export const SELF_TESTS = [
  // Fires: the shipped sentences this check was built from.
  ['هيتسجل المبلغ كله دين على حساب العميل، ومش هيدخل الدرج.', 'هي'],
  ['لو الفاتورة فيها السعر المعتمد، اكتبه هنا. بيتسجّل شاهد تاني على السعر، ومش إجباري.', 'بي'],
  ['حساب المالك هو اللي بيقدر يعمل مستخدمين.', 'اللي'],
  // Fires: particles that cannot appear in MSA.
  ['دي مشكلة لازم نحلها', 'دي'],
  ['خلاص اتحفظ', 'خلاص'],
  ['الملف ده كبير أوي', 'ده'],
  // THE WIDENING'S OWN PROOF, from the sentence that showed the list was too narrow: audit.subtitle
  // shipped as «كل عملية مسجّلة: مين عملها، وإمتى، وعلى إيه، وبكام.» with four Egyptian forms and the
  // detector returned []. Each of those four is now a case, so the list cannot silently narrow again.
  ['كل عملية مسجّلة: مين عملها، وإمتى، وعلى إيه، وبكام.', 'مين'],
  ['الفرق لازم يكون ليه سبب مكتوب', 'ليه'],
  ['لا حاجة لإعادة المحاولة', 'حاجة'],
  // Does not fire: MSA sentences that a naive list would report.
  ['كل عملية مسجَّلة: من نفّذها، ومتى، وعلى ماذا، وبكم.', null],
  ['الفرق يجب أن يكون له سبب مكتوب قبل الإقفال', null],
  ['يُسجَّل المبلغ بالكامل دينًا على حساب العميل، ولا يدخل الدرج.', null],
  [
    'السلة في هذا التبويب ما زالت مفتوحة. إغلاق التبويب لا يحذفها: تبقى محفوظة وتعود عند فتح الشاشة مرة أخرى.',
    null,
  ],
  ['نفس التركيز والشكل. يبقى القرار للصيدلي', null],
  ['الأدوار المبنية تأتي من مصفوفة الصلاحيات في الكود ولا يمكن تعديلها من هنا.', null],
  ['الكود لا يطابق أي دواء مسجّل', null],
  ['بيانات المنتجات والأسعار من قاعدة البيانات', null],
  ['هيئة الدواء المصرية تشترط نسبة العمل إلى مؤلفه', null],
  ['البيع برخصة، والبيع الآجل ممنوع', null],
  ['لا يمكن تسجيل هذا الفرع دون تشغيل رمز QR', null],
  ['أصناف غير معرّفة المادة الفعالة. غياب التنبيه لا يعني السلامة', null],
];
