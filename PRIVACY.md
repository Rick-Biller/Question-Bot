# v3.1 current notice — opt-in channel answer history

Each participant can independently opt in to indexing future message IDs in the configured question channel, grouped by the most recent actual bot question. The bot does not record other channels or nonparticipant messages in this mode, and does not store message bodies, attachments or deleted content. The personal answer view is restricted to the viewer's own messages. The owner must be a participant and have channel and message-history access; the other author must separately enable sharing before owner review. Staff cannot use this review. Existing voluntary shared-reply bookmarks retain their separate sharing rules. Old direct-reply consent is not expanded without a new choice. Disable & clear and sharing revocation remain accessible in Answer Settings. The trusted hosting operator may access stored metadata; this is not a guarantee of confidentiality from the database operator.

For expanded opt-in authors, on-demand review retrieves original messages from Discord, shows a short live text preview for non-adult questions, and links to the original. Adult/intimacy questions and legacy direct-only consent are link-only. No permanent message-body archive, deleted-message archive, relationship profiling, broad history scraping or AI analysis is implemented. Do not send protected health, financial or other legally sensitive information into bot-assisted question history. The operator must review applicable policy and provide a clear notice/contact and deletion/backup retention process before deploying. See https://support-dev.discord.com/hc/en-us/articles/8563934450327-Discord-Developer-Policy and https://support-dev.discord.com/hc/en-us/articles/8562894815383-Discord-Developer-Terms-of-Service.

Live deletion removes message references and associated bookmarks; missed deletions are checked during answer review. Previously displayed private panels can show old content until refreshed or closed; the bot cannot retract copies, screenshots or old exports. No automatic backfill of messages sent before opt-in or while offline. A reset retains a minimal boundary marker so later messages cannot be attached to an earlier question by mistake. Older sections below describe historical versions and are superseded by this notice where inconsistent.

---

# v3.0 owner answer review

The configured owner can review posted questions if they are a participant and can view the channel and its message history. The screen only shows tracked reply references that the viewer is permitted to access under the existing consent and sharing settings. It does not copy answer contents into the bot, grant staff access, or infer unanswered status from missing visible links. Existing personal data deletion and consent controls remain in Answer Settings.

# v2.9 quick collection actions

Public Save and Favorite buttons create private bookmarks only for the clicking participant, and public labels never reveal personal saved status. Save Reply accesses only permitted reply references, not message content. Owner access still requires the collection owner's opt-in. Removing a reference affects only the requesting participant's collection and never deletes the original Discord reply. Existing deletion and full-reset behavior remains in place.

---

# Data handling notice for the two participants
The bot posts its own questions and tracks direct reply links only after you enable tracking in Our Answers > Consent / sharing. It stores question records, channel/message/user IDs, consent and sharing settings, schedule, and management activity. It does not store the text of replies, use reply data for AI analysis, or collect message attachments. The v3.1 notice above supersedes older direct-reply-only descriptions. Message links may expose your replies to someone who already has Discord channel permission if you explicitly share them. The owner and hosting/database operator can access the stored metadata, so the deployment must be trusted. You can revoke consent, remove your saved links, or delete your original Discord reply. Existing downloaded exports cannot be remotely deleted. Database backups may retain older metadata until the operator removes them. The operator must provide their own contact and deletion/backup retention process before deployment and respond to applicable data requests. Do not enter sensitive information into bot management forms. Use a private age-restricted channel for adult topics and share only what you want to. The optional offline compatibility journal is separate, voluntary, and uses new entries supplied directly by both people; exports are unencrypted and should be treated as private.

Clicking Uncomfortable to Answer records only your user ID and question post ID as a private skip marker. It is shown only to you through the bot interface (the trusted database operator may still access records); no reason, public announcement, compatibility use or export. You can clear it individually or remove your saved data. A tracked direct reply clears the marker. Do not share your precise address, full legal name, school or workplace name; basic questions are optional.

Since v1.4, a skip also requests a shared replacement question. Both participants can see the new question and replacement status in history, but the bot does not identify who requested it. Undoing a private marker does not retract a replacement.

## v1.5 update (supersedes the earlier skip visibility wording)
Skip and vote actions now store participant ID, question post ID, action, time and whether the participant opted in to sharing named skip history. No reason is requested or recorded. Participants with the skip_logs permission can search their own action history and another participant's actions only if that participant enabled sharing at the time of the action and still enables sharing. Sharing is off by default. Turning sharing off hides past shared events from other participants; removing saved data deletes your events and votes. Undo or a later reply may clear a current marker but does not delete historical actions. The general log channel receives generic activity notices without identities or question text. The operator can access database metadata and must disclose this to both participants. Skip actions are not used to infer personality, sexual preferences, relationship compatibility or personal flaws. Old private markers are not retroactively published. No participant must answer a question, even when a shared replacement requires two votes.

## v1.6 personal collections and progress
A participant can save a question reference or a permitted direct-reply reference in their own Remember or Favorites collection. No reply text is copied. Other roles cannot browse someone else's collection; only the configured owner may view it after the saver explicitly opts in. Reply-author sharing is separately enforced. Owner access can be revoked, bookmarks removed, and all personal saved data deleted through the existing privacy menu. The trusted operator may still access database metadata, so disclose this before use. Postponement stores question post ID and return eligibility time, not a personal reason or the requester identity. Progress displays your own recorded reply counts and optional shared aggregate both-answered counts, never a ranking or relationship assessment. No data is used for compatibility scoring. Normal conversation is not monitored. Existing privacy controls and deletion obligations continue to apply.

## v1.8 shortcut
My Menu on a question opens a private screen for the clicking participant. It uses the same collection, reply-sharing and consent controls as /menu. It does not reveal other participants' personal collections or change the public question. Existing owner access remains consent-based.


## v1.9 private panel reuse
Active panel handles exist only in process memory, separately for each user in the configured guild. No interaction tokens or panel handles are persisted or logged. A participant's panel cannot be reused by the other participant. Private panel content never replaces a public question. Existing consent, skip history and collection restrictions are unchanged.

## v2.0 menu separation
The /menu command and daily My Menu shortcut contain personal tools only. /owner is restricted by existing management grants; only the configured owner can manage grants or browse another participant's consent-shared saved items. A staff grant alone does not expose a participant's private saved items or reply links. Named skip details retain the participant, permission and sharing checks. Both commands reuse one ephemeral panel per caller when possible; switching to the personal menu replaces the management screen. No new data is collected.

## v2.3 audit and previews
Management activity now retains actor ID, timestamp, event label, configuration changes and operational metadata. Do not put personal or intimate information in custom appearance fields: configured titles/templates/footers may appear in administrative audit records. Test posts contain a sample question with visible configured mentions but no notifications; preview buttons do not record participant actions. No answer content is copied, and the existing skip identity and collection sharing controls remain unchanged.

## v2.4 public vote count
In vote mode both participants can see the aggregate count (0/2, 1/2, 2/2) on the question button. Because there are only two participants, each may infer whether the other voted from the count and their own action. The public UI does not identify voters or whether a vote came from the Uncomfortable button. Named logs retain opt-in sharing and reason-free behavior. Removing saved data removes stored votes and queues a component refresh.

## v2.7 reset behavior
Resetting questions changes their pool eligibility only; historical posts, permitted reply links, personal collections, skip events and consent remain. Existing owner/staff recycle grants control reset access. Reset logs include question IDs and counts, not private answers. Personal data deletion remains a separate participant-controlled action.


## v2.8 update (supersedes v2.7 reset behavior)
Personal tracking, sharing and deletion controls are under /menu → My Questions → Answer Settings. A confirmed owner/authorized staff question reset removes the selected questions' historical post metadata, related reply links, saved references, votes and skip actions for both participants, and queues bot-authored original posts for deletion. This does not delete either participant's Discord messages, previously downloaded exports, audit logs or database backups. Consent and sharing settings remain unchanged. The deletion queue contains only bot message and channel IDs, retry counts and timing until cleanup succeeds. Participants should be informed about this reset behavior before use.
