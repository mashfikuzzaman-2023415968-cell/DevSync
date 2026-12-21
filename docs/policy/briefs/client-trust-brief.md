# DevSync Client Trust & Review System (brief)

Source brief from Taeen (team leader), 2026-12-21, kept word for word. DEVSYNC_BUILD_SPEC.md §25 says what DevSync builds from it; where they differ, §25 and DECISIONS D366–D395 win.

---

DevSync Client Trust & Review System

Overview


The DevSync Client Trust & Review System is a two-sided reputation feature that allows developers to evaluate clients based on their payment reliability, communication, fairness, and overall project experience.

Just as clients can review developers, developers should also be able to review clients. This helps developers make informed decisions before bidding on projects and encourages clients to maintain professional relationships.

Client Reputation Profile


Every client will have a public reputation profile containing:

Overall client rating (out of 5).
Number of completed projects.
Number of on-time payments.
Number of late payments.
Number of unresolved payment disputes.
Percentage of developers willing to work with the client again.
Written reviews from previous developers.


Review Categories

Developers can rate clients in five categories:

Payment Reliability: Whether the client releases approved milestone payments on time.
Communication: Responsiveness, clarity, and professionalism when communicating with developers.
Requirement Clarity: Whether project requirements are clear and consistent.
Fairness: Whether the client maintains reasonable expectations, workload, and revision requests.
Overall Experience: The developer’s overall experience working with the client.


Developers can also provide written feedback after completing a project.

Verified Payment History


DevSync should calculate payment reliability using actual platform payment records rather than relying entirely on subjective reviews.

Payment records can be categorized as:

On Time: Payment released within the agreed payment period.
Late: Payment released after the agreed payment period.
Pending: Payment deadline has not yet passed.
Disputed: Payment is under dispute or temporarily frozen.


A disputed payment should not automatically be classified as late or treated as evidence of client misconduct.

How the System Works


A client publishes a project.
Developers browse available projects.
Developers can view the client’s reputation profile before bidding.
They review payment history, ratings, and previous feedback.
Developers decide whether to submit a bid.
After project completion, developers become eligible to review the client.
DevSync verifies the reviewer’s project participation.
The client’s reputation profile is updated.
The updated profile becomes visible to developers considering future projects.


Additional Features


A. Double-Blind Reviews

Neither party can see the other’s review until both have submitted their reviews or the review period has expired. This helps reduce retaliatory ratings.

B. Client Response

Clients can respond publicly to reviews to explain their perspective, but they cannot silently delete legitimate negative feedback.

C. Verified Reviews

Only developers who have actually worked with the client on a qualifying project can submit reviews.

D. Client Reputation History

Developers can view how a client’s reputation has changed over time.

E. Bidding Preferences

Developers can apply optional filters when searching for projects, such as:

Minimum client rating.
Minimum number of completed projects.
Exclude clients with unresolved disputes.


These filters help developers choose projects based on their own preferences without automatically preventing clients from receiving bids.

Integration with DevSync’s Existing Reputation System


Client reputation should remain separate from the existing research-based worker reputation model.

Developer Reputation	Client Reputation
Competency	Payment reliability
Communication proficiency	Communication
Teamwork capacity	Requirement clarity
Project reviews	Fairness
Timeliness	Overall experience
Re-employment status	Developer willingness to work again

This separation preserves the research-based worker reputation model while introducing a complementary client evaluation system.

Expected Benefits


Builds trust between developers and clients.
Helps developers avoid unreliable or unprofessional working relationships.
Encourages timely payments and clear communication.
Makes project bidding more transparent.
Reduces the risk of disputes and poor project experiences.
Creates a balanced, two-sided reputation ecosystem.


Core Idea: DevSync should not only help clients find reliable developers; it should also help developers find reliable clients. Both sides should be accountable for maintaining a trustworthy crowdsourcing environment.
