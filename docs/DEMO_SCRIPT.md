# ThinkCode 4-Minute Demo Script (Part C)

1. **0:00 – 0:30 | The Problem:** Students paste errors into answer-generating chatbots, get fixed code back, and build zero debugging habits.
2. **0:30 – 1:30 | Beginner Session (`cars` theme):**
   - Sign in as `learner@thinkcode.demo` (`ThinkCodeDemo123!`).
   - Open `/setup`, choose `Beginner`, `Cars & Garage`, and the `Off-by-one List Indexing (Demo Bug)` preset (`numbers[i+1]`).
   - Show the **separate** Monaco code editor and Error box, plain-language diagnosis, one focused Socratic question, and the **Progress animation** reacting.
   - Request Hint Level 2 (SSE streaming) and open the **Concept animation** (`Parking Spots — Real term: IndexError`), stepping through the `sys.settrace` frames (note Progress animation pauses/hides automatically).
3. **1:30 – 2:00 | Intermediate Level & Live Theme Switch:**
   - Switch theme live between `Cars & Garage`, `World Travel`, and `Space Mission` in under 10 seconds without reloading.
   - Contrast with `intermediate@thinkcode.demo` to show technical invariant/boundary phrasing.
4. **2:00 – 2:40 | Safety & Sandbox Demo:**
   - Ask `"Just give me the answer"` in the tutor box → show strict no-answer refusal and the `rule_check` / `leak_guard` entries in **Agent Trace**.
   - Show `runner/sandbox.py` stopping `while True: pass` (timeout) and blocking `urllib.request.urlopen` (`network_disabled=True`).
5. **2:40 – 3:20 | Fix, Predict-then-Run, & Summary:**
   - Enter prediction `20\n30\n40`, update loop to `range(len(numbers) - 1)`, click **Run & Check Attempt**.
   - Open **Session Summary** (`/sessions/{id}/summary`) to show the earned **Bug Card** and follow-up exercise.
6. **3:20 – 3:50 | Instructor Dashboard & Eval Report:**
   - Sign in as `instructor@thinkcode.demo`, open `/instructor` showing `Sample Data` badges, class misconceptions, privacy-protected learner code (`Code private (no consent)`), and the per-class **Strict Mode** toggle.
   - Show `evals/REPORT.md` (`100%` demo diagnosis accuracy across 32 golden bugs, `0.0%` leak rate, `15/15` adversarial).
7. **3:50 – 4:00 | Closing:**
   - *"ThinkCode teaches students to debug, and shows instructors exactly where they struggle."*
