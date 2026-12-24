# PRD: a loan can pause

A member who is ill or away cannot bring a tool back. Today the desk extends the loan again and again.

## User Stories

1. As the head of desk, I set the reasons for a pause and its longest length, so that each clerk pauses a loan the same way.
2. As a desk clerk, I pause a loan for a member who is ill or away, and end the pause, so that the loan does not run on in that time.

## Acceptance Criteria

- AC-001 (story 1): A new page Pause rules lists the reasons. The head of desk adds, renames and removes a reason.
- AC-002 (story 1): The page holds the longest length of a pause, in days, from 1 to 60.
- AC-003 (story 2): A clerk pauses a loan that is out, with a reason and an end date within the longest length.
- AC-004 (story 2): A clerk ends a pause early. A pause ends by itself on its end date.
- AC-005 (story 2): A paused loan is not late, and its due date moves by the days of the pause.
