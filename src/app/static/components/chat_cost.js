// The Ask chat's allowance line (designs/chat_design.md section 8), shown muted under each answer: the questions
// left today out of config.CHAT_DAILY_QUESTIONS, from the response's `cost` {questions_today, questions_limit}
// (src/app/api/chat.py). The page may be a client's, so it never shows a price or tokens; without a limit it shows
// nothing.

export function costText(res) {
  const c = (res && res.cost) || {};
  if (c.questions_limit == null || c.questions_today == null) return '';
  const left = Math.max(0, c.questions_limit - c.questions_today);
  return `${left} of ${c.questions_limit} question${c.questions_limit === 1 ? '' : 's'} left today`;
}
