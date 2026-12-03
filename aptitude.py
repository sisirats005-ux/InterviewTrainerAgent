"""Original placement aptitude questions with topic coverage and worked explanations."""
from __future__ import annotations
import random
from typing import Any

TOPICS = {
 "Quantitative Aptitude": ["Number Systems", "Percentages", "Profit and Loss", "Simple and Compound Interest", "Time and Work", "Time, Speed and Distance", "Ratio and Proportion", "Averages", "Probability", "Permutations and Combinations", "Mixtures and Allegations", "Problems on Ages"],
 "Logical Reasoning": ["Coding and Decoding", "Blood Relations", "Direction Sense", "Seating Arrangements", "Puzzles", "Series", "Syllogisms", "Data Sufficiency", "Statement and Conclusion", "Analogy"],
 "Verbal Ability": ["Reading Comprehension", "Synonyms and Antonyms", "Sentence Correction", "Grammar", "Fill in the Blanks", "Para Jumbles", "Vocabulary"],
 "Data Interpretation": ["Tables", "Bar Graphs", "Pie Charts", "Line Graphs", "Caselets"],
}
COMPANY_PATTERNS = {"TCS": ["Quantitative Aptitude", "Logical Reasoning", "Verbal Ability"], "Infosys": ["Logical Reasoning", "Verbal Ability", "Quantitative Aptitude"], "Wipro": ["Quantitative Aptitude", "Logical Reasoning"], "Accenture": ["Logical Reasoning", "Verbal Ability", "Data Interpretation"], "Cognizant": ["Quantitative Aptitude", "Logical Reasoning", "Verbal Ability"], "Capgemini": ["Quantitative Aptitude", "Logical Reasoning", "Data Interpretation"], "IBM": list(TOPICS), "Practice simulation": list(TOPICS)}

# Each row: prompt, four choices, correct choice index, explanation. The two items
# per topic are independently written and have distinct reasoning, not reworded copies.
BANK = {
("Quantitative Aptitude", "Number Systems"): [
("What is the least positive integer that leaves remainders 2 and 3 when divided by 5 and 7, respectively?", ["12", "17", "23", "32"], 1, "17=5×3+2 and 7×2+3."),
("How many positive divisors does 72 have?", ["8", "10", "12", "14"], 2, "72=2³×3², so the divisor count is (3+1)(2+1)=12."),
("Which condition guarantees an integer is divisible by 9?", ["Its last digit is 9", "It is even", "Its digit sum is divisible by 9", "Its first digit is 9"], 2, "The divisibility rule for 9 uses the sum of the digits."),
],
("Quantitative Aptitude", "Percentages"): [
("A $240 service fee rises by 15%. What is the new fee?", ["$264", "$276", "$280", "$285"], 1, "15% of 240 is 36; 240+36=$276."),
("A laptop costs $800, then receives successive discounts of 20% and 10%. What is its final price?", ["$560", "$576", "$600", "$640"], 1, "800×0.80×0.90=$576; successive discounts are multiplicative."),
("Output rises from 160 to 200 units. What is the percentage increase?", ["20%", "25%", "40%", "80%"], 1, "40/160×100=25%."),
],
("Quantitative Aptitude", "Profit and Loss"): [
("A lamp bought for $48 is sold for $60. Find the profit percentage on cost.", ["20%", "25%", "30%", "80%"], 1, "Profit=$12; 12/48×100=25%."),
("An item costing $150 is sold at a 12% loss. Find its sale price.", ["$128", "$132", "$138", "$168"], 1, "$150×0.88=$132."),
("An item costs $80, is marked 25% above cost, then discounted 10%. Find the profit.", ["$8", "$10", "$12", "$18"], 1, "Marked price=$100; discounted price=$90; profit=$10."),
],
("Quantitative Aptitude", "Simple and Compound Interest"): [
("Find simple interest on $2,000 at 6% per year for 3 years.", ["$240", "$300", "$360", "$3,600"], 2, "2000×6×3/100=$360."),
("Find the amount on $1,000 after 2 years at 10% annual compound interest.", ["$1,100", "$1,200", "$1,210", "$1,220"], 2, "1000×1.10²=$1,210."),
("Simple interest over 4 years is $320. What is the interest per year?", ["$40", "$64", "$80", "$128"], 2, "Simple interest accrues evenly: 320/4=$80."),
],
("Quantitative Aptitude", "Time and Work"): [
("Maya completes a task in 12 days and Luis in 18. How long together?", ["6 days", "7.2 days", "8 days", "15 days"], 1, "Combined rate=1/12+1/18=5/36; time=36/5=7.2 days."),
("A pump fills a tank in 8 hours. What fraction does it fill in 3 hours?", ["1/8", "3/8", "5/8", "3/5"], 1, "At 1/8 per hour, 3 hours fills 3/8."),
("Six workers finish in 10 days. How long for 15 equally productive workers?", ["3 days", "4 days", "6 days", "25 days"], 1, "Work=60 worker-days; 60/15=4 days."),
],
("Quantitative Aptitude", "Time, Speed and Distance"): [
("A cyclist travels 42 km in 2.8 hours. Find average speed.", ["12 km/h", "15 km/h", "18 km/h", "20 km/h"], 1, "42/2.8=15 km/h."),
("A 180-m train passes a signal in 12 seconds. Find its speed in km/h.", ["45", "54", "60", "72"], 1, "180/12=15 m/s; 15×3.6=54 km/h."),
("Two runners 300 m apart run toward each other at 4 and 6 m/s. When do they meet?", ["20 s", "25 s", "30 s", "50 s"], 2, "Closing speed=10 m/s; 300/10=30 seconds."),
],
("Quantitative Aptitude", "Ratio and Proportion"): [
("Divide $84 in the ratio 3:4. Find the smaller share.", ["$28", "$36", "$48", "$56"], 1, "Seven parts each worth $12; the smaller share is 3×12=$36."),
("Five notebooks cost $17.50. What do eight cost at the same rate?", ["$24", "$26", "$28", "$30"], 2, "Unit price=$3.50; 8×3.50=$28."),
("Red and blue tiles are in ratio 2:5. Of 42 tiles, how many are blue?", ["12", "24", "30", "35"], 2, "Seven parts each equal 6; blue=5×6=30."),
],
("Quantitative Aptitude", "Averages"): [
("Find the average of 14, 18, 22, and 26.", ["18", "20", "21", "22"], 1, "Their sum is 80; 80/4=20."),
("Five quiz scores average 76. Four total 292. Find the fifth.", ["68", "76", "84", "88"], 3, "Five total 380; 380−292=88."),
("A runner logs 3 km in each of four weeks and 7 km in week five. Find the average.", ["3.4 km", "3.8 km", "4 km", "4.2 km"], 1, "Total=19 km; 19/5=3.8 km."),
],
("Quantitative Aptitude", "Probability"): [
("A fair die is rolled. Probability of an even number?", ["1/6", "1/3", "1/2", "2/3"], 2, "Three of six outcomes are even: 3/6=1/2."),
("A bag has 3 green and 2 yellow tokens. Probability of drawing yellow?", ["1/5", "2/5", "1/2", "3/5"], 1, "Two favourable tokens out of five: 2/5."),
("Two fair coins are tossed. Probability of exactly one head?", ["1/4", "1/3", "1/2", "3/4"], 2, "HT and TH are two of four equally likely outcomes."),
],
("Quantitative Aptitude", "Permutations and Combinations"): [
("How many 3-letter arrangements can be made from A, B, C, D without repetition?", ["12", "18", "24", "64"], 2, "4×3×2=24 arrangements."),
("Choose a 2-person committee from 6 volunteers. How many choices?", ["12", "15", "30", "36"], 1, "Order does not matter: 6×5/2=15."),
("How many arrangements of the distinct letters in CAT?", ["3", "6", "9", "27"], 1, "3!=6."),
],
("Quantitative Aptitude", "Mixtures and Allegations"): [
("A 12-L drink is 25% syrup. How much pure syrup raises it to 40%?", ["2 L", "3 L", "4 L", "5 L"], 1, "(3+x)/(12+x)=0.4, hence x=3 L."),
("How much 30% saline mixes with 10 L of 50% saline to make 40% saline?", ["5 L", "10 L", "15 L", "20 L"], 1, ".30x+5=.40(x+10), so x=10 L."),
("A 20-kg blend has A:B in ratio 3:2. Find the mass of A.", ["8 kg", "10 kg", "12 kg", "15 kg"], 2, "A is 3/5 of 20 kg, or 12 kg."),
],
("Quantitative Aptitude", "Problems on Ages"): [
("Nia is 4 years older than her brother; their ages total 30. How old is Nia?", ["13", "15", "17", "19"], 2, "Brother=x; 2x+4=30, so x=13 and Nia=17."),
("A parent is three times a child's age. In 12 years the parent is twice the child's age. Child's current age?", ["8", "10", "12", "14"], 2, "3x+12=2(x+12), giving x=12."),
("Eli was 10 four years ago. How old will Eli be six years from now?", ["16", "18", "20", "22"], 2, "Eli is 14 now, so will be 20 in six years."),
],
("Logical Reasoning", "Coding and Decoding"): [
("Shift every letter one place forward. How is MINT encoded?", ["NJOU", "LHMS", "NJOQ", "NJMU"], 0, "M→N, I→J, N→O, T→U."),
("Using A=1, B=2, etc., encode DOG.", ["4-15-7", "3-14-6", "4-14-7", "5-15-8"], 0, "D=4, O=15, G=7."),
("Reverse each word's letters. Decode NOITACUDE.", ["EDUCATION", "EQUATION", "LOCATION", "DURATION"], 0, "Reversing NOITACUDE gives EDUCATION."),
],
("Logical Reasoning", "Blood Relations"): [
("Ravi says: ‘The woman is the daughter of my mother's only son.’ How is she related to Ravi?", ["Sister", "Daughter", "Niece", "Cousin"], 1, "Ravi is his mother's only son; her daughter is Ravi's daughter."),
("Ava is Ben's sister. Ben is Cara's father. Ava is Cara's ____.", ["Mother", "Aunt", "Sister", "Cousin"], 1, "A father's sister is an aunt."),
("Leah's father is Omar's brother. Omar is Leah's ____.", ["Father", "Uncle", "Grandfather", "Cousin"], 1, "Her father's brother is her uncle."),
],
("Logical Reasoning", "Direction Sense"): [
("Walk 5 km north, then 12 km east. How far from the start?", ["7 km", "12 km", "13 km", "17 km"], 2, "Pythagoras: √(5²+12²)=13 km."),
("Facing east, turn left, then right, then right. Which way now?", ["North", "South", "East", "West"], 1, "East→north→east→south."),
("Walk 4 km south and 3 km west. Which direction from the start?", ["North-east", "South-east", "South-west", "North-west"], 2, "The final position is both south and west."),
],
("Logical Reasoning", "Seating Arrangements"): [
("A, B, C sit in a row. B is between A and C; A is left of B. Who sits in the middle?", ["A", "B", "C", "Cannot determine"], 1, "The order is A-B-C."),
("P, Q, R, S sit in a row. P is left of Q; R right of Q; S right of R. Far right?", ["P", "Q", "R", "S"], 3, "The order is P-Q-R-S."),
("Jo sits opposite Kim at a round table. Lee is immediately clockwise from Jo. Who is immediately counterclockwise from Jo?", ["Kim", "Lee", "Cannot determine", "Jo"], 2, "The number of seats and other positions are unspecified."),
],
("Logical Reasoning", "Puzzles"): [
("Three boxes labelled Apples, Oranges, Mixed are all wrongly labelled. From which box draw one fruit to identify all boxes?", ["Apples", "Oranges", "Mixed", "Any box"], 2, "The Mixed label must be wrong, so that box contains one fruit type; that draw identifies it and the other labels follow."),
("A 3-digit lock code uses 1,2,3 once each, is above 200, and is odd. Which code works?", ["123", "213", "231", "312"], 1, "213 is above 200, ends odd, and uses each digit once."),
("Tasks W, X, Y, Z: W before X, Y after X, Z before W. Which must be last?", ["W", "X", "Y", "Z"], 2, "The order is Z-W-X-Y."),
],
("Logical Reasoning", "Series"): [
("Find the next term: 4, 9, 14, 19, ?", ["22", "23", "24", "25"], 2, "Add 5 each time: 19+5=24."),
("Find the next term: 3, 6, 12, 24, ?", ["36", "42", "48", "54"], 2, "Each term doubles; next is 48."),
("Find the next term: 1, 4, 9, 16, ?", ["20", "24", "25", "36"], 2, "These are 1²,2²,3²,4²; next is 5²=25."),
],
("Logical Reasoning", "Syllogisms"): [
("All tulips are flowers. Some flowers are fragrant. Must some tulips be fragrant?", ["Yes", "No; it does not follow", "All flowers are tulips", "No flowers are fragrant"], 1, "The fragrant flowers could be flowers other than tulips."),
("No pilots are careless. All test pilots are pilots. What follows?", ["Some test pilots are careless", "No test pilots are careless", "All pilots are test pilots", "No test pilots are pilots"], 1, "Test pilots are pilots, and no pilot is careless."),
("Some books are novels. All novels are fiction. What follows?", ["Some books are fiction", "All books are fiction", "No books are fiction", "All fiction is novels"], 0, "The books that are novels are fiction, so some books are fiction."),
],
("Logical Reasoning", "Data Sufficiency"): [
("Find x. (1) x+4=11. (2) x is positive. Which is sufficient?", ["1 alone", "2 alone", "Both together", "Neither"], 0, "Statement 1 gives x=7; positivity alone does not identify x."),
("Is integer n even? (1) n is divisible by 4. (2) n is an integer.", ["1 alone", "2 alone", "Both together", "Neither"], 0, "An integer divisible by 4 is necessarily even."),
("Find a rectangle's area. (1) length=8. (2) width=3.", ["1 alone", "2 alone", "Both together", "Either alone"], 2, "Area needs both dimensions; together they give 8×3=24."),
],
("Logical Reasoning", "Statement and Conclusion"): [
("The library stays open until 9 p.m. during exam week. Does this prove students can borrow books at 8 p.m.?", ["Yes", "No; it does not follow", "It closes at 8", "Statement is contradictory"], 1, "Opening hours do not specify when borrowing services are available."),
("Every application is checked for completeness before review. Conclusion: completeness checking precedes review.", ["Follows", "Does not follow", "All are rejected", "Completeness is optional"], 0, "The sequence is explicitly stated."),
("A shuttle is offered on weekdays. Is it offered on Saturday?", ["Yes", "No; it does not follow", "Every day", "It is free"], 1, "Weekday service provides no evidence of Saturday service."),
],
("Logical Reasoning", "Analogy"): [
("Thermometer : temperature :: barometer : ?", ["Wind", "Air pressure", "Humidity", "Rainfall"], 1, "A thermometer measures temperature; a barometer measures air pressure."),
("Seed : plant :: egg : ?", ["Nest", "Bird", "Feather", "Shell"], 1, "A seed can develop into a plant; an egg can develop into a bird."),
("Keyboard : typing :: brush : ?", ["Painting", "Cleaning", "Measuring", "Cutting"], 0, "A keyboard is used for typing; a brush can be used for painting."),
],
("Verbal Ability", "Reading Comprehension"): [
("A city pilot added frequent buses to its busiest route. Waiting time fell, while total travel time changed little. What improved most?", ["Waiting time", "Route length", "Fare price", "Total travel time"], 0, "The passage explicitly reports lower waiting time."),
("A team monitored error rates after a small rollout and expanded after a stable week. Why expand?", ["Stable monitored results", "Rollout delayed forever", "Users requested fewer features", "Testing stopped"], 0, "Expansion followed a stable week of monitoring."),
("Reusable containers cost more initially but reduced packaging purchases over six months. Best conclusion?", ["They may lower packaging spending over time", "They cost less on day one", "They eliminate all waste", "They cannot be reused"], 0, "The passage supports lower ongoing packaging purchases, not broader claims."),
],
("Verbal Ability", "Synonyms and Antonyms"): [
("Choose the closest synonym of 'meticulous'.", ["Careless", "Thorough", "Hasty", "Ordinary"], 1, "Meticulous means very attentive to detail; thorough is closest."),
("Choose the antonym of 'scarce'.", ["Rare", "Limited", "Abundant", "Insufficient"], 2, "Scarce means in short supply; abundant means plentiful."),
("Choose the closest synonym of 'mitigate'.", ["Worsen", "Lessen", "Predict", "Ignore"], 1, "Mitigate means make less severe."),
("Choose the antonym of 'transparent' meaning clear.", ["Obvious", "Lucid", "Opaque", "Plain"], 2, "Opaque is the opposite of clear or easy to understand."),
],
("Verbal Ability", "Sentence Correction"): [
("Correct: 'Neither the manager nor the analysts was available.'", ["Neither the manager nor the analysts were available.", "Neither the manager or the analysts were available.", "Neither the manager nor the analysts is available.", "Neither manager nor analysts was available."], 0, "With neither…nor, the verb agrees with the nearer plural subject, analysts."),
("Choose the correction: 'She has worked here since five years.'", ["She has worked here for five years.", "She worked here since five years.", "She has work here for five years.", "She is working here since five years."], 0, "Use 'for' with a duration and present perfect for an action continuing now."),
("Correct: 'The report, along with its appendices, are ready.'", ["The report, along with its appendices, is ready.", "The report along with its appendices are ready.", "The report, and its appendices, is ready.", "The report with its appendices were ready."], 0, "The main subject 'report' is singular; the added phrase does not change agreement."),
],
("Verbal Ability", "Grammar"): [
("Choose the correct sentence.", ["Each of the proposals has merit.", "Each of the proposals have merit.", "Each proposals has merit.", "Each of proposals have merit."], 0, "Each is singular and takes 'has'."),
("Complete: 'If I ___ earlier, I would have caught the train.'", ["leave", "left", "had left", "would leave"], 2, "Third conditional: if + past perfect, would have + participle."),
("Choose the formal pronoun: 'The committee submitted ___ final recommendation.'", ["their", "its", "it's", "them"], 1, "The singular collective noun committee takes the possessive 'its' here."),
],
("Verbal Ability", "Fill in the Blanks"): [
("The engineer checked the figures twice ___ avoid an error.", ["so that", "in order to", "despite", "whereas"], 1, "'In order to' correctly introduces purpose."),
("The proposal was concise, ___ it addressed every requirement.", ["yet", "unless", "because of", "since"], 0, "Yet signals the contrast between brevity and completeness."),
("Please send the revised file ___ noon for review.", ["by", "between", "among", "during"], 0, "'By noon' expresses a deadline."),
],
("Verbal Ability", "Para Jumbles"): [
("Order the ideas: (1) Test the change with users. (2) Identify the friction point. (3) Sketch an improvement.", ["2-3-1", "1-2-3", "3-1-2", "2-1-3"], 0, "Identify the issue, devise a response, then test it."),
("Order: (1) Stored data is validated. (2) A form collects details. (3) Valid entries are saved.", ["2-1-3", "1-3-2", "3-2-1", "2-3-1"], 0, "Collect, validate, then save."),
("Order: (1) Compare results with baseline. (2) Record a baseline. (3) Run the new process for a week.", ["2-3-1", "3-1-2", "1-2-3", "2-1-3"], 0, "Record baseline before trial, then compare."),
],
("Verbal Ability", "Vocabulary"): [
("In 'The mediator remained impartial', what does impartial mean?", ["Unbiased", "Uncertain", "Unprepared", "Unfriendly"], 0, "Impartial means not favouring one side."),
("A discrepancy between totals is a(n) ____.", ["Difference or inconsistency", "Prediction", "Summary", "Agreement"], 0, "A discrepancy is a mismatch between values expected to agree."),
("A pragmatic solution is ____.", ["Practical", "Theoretical", "Unrelated", "Temporary"], 0, "Pragmatic describes a workable, practical approach."),
],
("Data Interpretation", "Tables"): [
("Tickets closed: Mon 18, Tue 24, Wed 30. Total?", ["62", "70", "72", "78"], 2, "18+24+30=72."),
("Quarterly sales are 40, 50, 45, and 65. Find the mean.", ["45", "50", "52", "55"], 1, "Total=200; 200/4=50."),
("32 of 80 orders were online. What percentage?", ["32%", "40%", "48%", "60%"], 1, "32/80×100=40%."),
("Defects by line: A=6, B=9, C=5. How many more did B have than C?", ["2", "3", "4", "14"], 2, "9−5=4."),
("Tasks completed: week 1=27, week 2=36. Percentage increase?", ["25%", "30%", "33⅓%", "40%"], 2, "9/27×100=33⅓%."),
],
("Data Interpretation", "Bar Graphs"): [
("A chart shows 45 library visits Monday and 60 Tuesday. Difference?", ["10", "15", "20", "105"], 1, "60−45=15."),
("Scores are 18, 24, 30, and 28. Range?", ["6", "10", "12", "18"], 2, "30−18=12."),
("Units fall from 120 in April to 90 in May. Percentage decrease?", ["20%", "25%", "30%", "33⅓%"], 1, "30/120×100=25%."),
("Four branches sell 20, 35, 25, and 40 items. Average?", ["25", "30", "32.5", "35"], 1, "Total=120; average=30."),
("Product X sells 72 units and Y 48. Simplify X:Y.", ["2:3", "3:2", "4:3", "3:4"], 1, "72:48 divided by 24 gives 3:2."),
],
("Data Interpretation", "Pie Charts"): [
("A pie chart represents 360 applicants; engineering is 25%. How many?", ["72", "90", "108", "120"], 1, "0.25×360=90."),
("A 360° chart gives transport a 90° slice. What share is that?", ["1/8", "1/4", "1/3", "1/2"], 1, "90/360=1/4."),
("Budget shares: rent 30%, food 20%. What remains?", ["40%", "45%", "50%", "55%"], 2, "100−30−20=50%."),
("A 240-person survey gives option C 15%. How many chose C?", ["24", "30", "36", "40"], 2, "0.15×240=36."),
("A 72° slice corresponds to 54 students. Total represented?", ["216", "240", "270", "300"], 2, "72° is one fifth of 360°; 54×5=270."),
],
("Data Interpretation", "Line Graphs"): [
("Temperature rises from 18°C at 8 a.m. to 26°C at noon. Increase?", ["6°C", "8°C", "10°C", "44°C"], 1, "26−18=8°C."),
("Users rise from 1,200 in June to 1,500 in July. Percentage increase?", ["20%", "25%", "30%", "35%"], 1, "300/1200×100=25%."),
("Daily output is 14, 17, 16, 21, and 22. Average?", ["17", "18", "19", "20"], 1, "Sum=90; 90/5=18."),
("Machine output drops from 50 to 35. Percentage decrease?", ["15%", "25%", "30%", "35%"], 2, "15/50×100=30%."),
("Revenue is $40k, $46k, $52k in successive months. Linear next value?", ["$56k", "$58k", "$60k", "$62k"], 1, "The increase is $6k each month; next is $58k."),
],
("Data Interpretation", "Caselets"): [
("Of 40 workshop attendees, 60% chose Python and the rest chose SQL. How many chose SQL?", ["12", "16", "20", "24"], 1, "SQL is 40% of 40, or 16."),
("A shipment has 120 devices. 5% fail; 25 of the remaining are held. How many clear?", ["89", "95", "105", "114"], 0, "Six fail, leaving 114; 114−25=89."),
("A cafe sells 80 drinks: 35 tea and 29 coffee; the rest are juice. How many juice?", ["14", "16", "18", "22"], 1, "80−35−29=16."),
("A $12,000 project spends 40% on equipment and $3,600 on staffing. Remainder?", ["$2,400", "$3,600", "$4,800", "$7,200"], 1, "Equipment=$4,800; total spent=$8,400; remainder=$3,600."),
("A van travels 150 km on 12 L. Fuel required for 250 km at the same rate?", ["18 L", "20 L", "22 L", "24 L"], 1, "12×250/150=20 L."),
],
}

QUESTION_BANK: list[dict[str, Any]] = []
for category, topics in TOPICS.items():
    for ti, topic in enumerate(topics):
        rows = BANK[(category, topic)]
        for qi, (prompt, options, answer, explanation) in enumerate(rows, 1):
            QUESTION_BANK.append({"id": f"{category[:3].lower()}-{ti+1}-{qi}", "category": category,
                "topic": topic, "difficulty": ("Easy", "Medium", "Hard")[(qi-1) % 3],
                "question": prompt, "options": options, "answer": answer, "explanation": explanation})


def make_test(category: str = "All", difficulty: str = "All", company: str = "Practice simulation", count: int = 20) -> list[dict[str, Any]]:
    if category not in TOPICS and category != "All":
        category = "All"
    allowed = COMPANY_PATTERNS.get(company, list(TOPICS)) if category == "All" else [category]
    pool = [q for q in QUESTION_BANK if q["category"] in allowed and (difficulty == "All" or q["difficulty"] == difficulty)]
    if not pool:
        pool = [q for q in QUESTION_BANK if q["category"] in allowed]
    try:
        count = max(1, min(int(count), len(pool)))
    except (TypeError, ValueError):
        count = min(20, len(pool))
    return [{k: v for k, v in q.items() if k != "answer"} for q in random.sample(pool, count)]


def score_test(questions: list[dict[str, Any]], answers: dict[str, Any], negative_marking: float = 0.25) -> dict[str, Any]:
    try:
        negative_marking = max(0.0, min(1.0, float(negative_marking)))
    except (TypeError, ValueError):
        negative_marking = 0.25
    bank = {q["id"]: q for q in QUESTION_BANK}
    details, correct, attempted = [], 0, 0
    by_topic: dict[str, list[bool]] = {}
    for q in questions:
        source = bank.get(q.get("id"))
        if source is None:
            continue
        try:
            selected = int(answers.get(source["id"], ""))
            if not 0 <= selected < len(source["options"]):
                selected = None
        except (TypeError, ValueError):
            selected = None
        is_correct = selected == source["answer"]
        attempted += selected is not None
        correct += is_correct
        by_topic.setdefault(source["topic"], []).append(is_correct)
        details.append({"question": q, "selected": selected, "correct": is_correct,
                        "answer": source["answer"], "explanation": source["explanation"]})
    wrong = attempted - correct
    score = max(0, round((correct - wrong * negative_marking) / max(1, len(details)) * 100))
    return {"score": score, "correct": correct, "wrong": wrong, "unanswered": len(details)-attempted,
            "negative_marking": negative_marking, "details": details,
            "weak_topics": [t for t, vals in by_topic.items() if sum(vals)/len(vals) < .6],
            "category_scores": {t: round(sum(vals)/len(vals)*100) for t, vals in by_topic.items()}}
