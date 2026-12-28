---
title: Sharing & Syncing Projects
summary: Your projects and workspaces (teams, admins and members, folders), managing a project, inviting collaborators, and publishing versions.
place: project
---

## Where collaboration lives

Open the **Versions** view with **Versions and history** (top-right of the header). Everything about working with other people lives here, alongside the version tree — there is no separate sync screen.

## Sharing a project

In the Versions view, under **People**, enter a name and click **Share**. Latris creates a private online copy of the project. From then on you choose which versions collaborators can see.

## Your projects

After you sign in, the home page shows your projects as tiles, with your role on each. Click a project to open it. **New project** names a new one, in the workspace (and folder) you are looking at, and opens it. **Search projects**, in the bar across the top, finds a project by name wherever it is. The **☰** button beside the Latris name hides and shows the sidebar; your account badge, top right, has **Connected apps** and **Sign out**.

**Folders** sit above a workspace's projects. Click a folder to open it and see its projects; the workspace's name above them takes you back. Drag a project onto a folder to file it there, or use **Move to folder…** in its menu.

Each project's **⋯** menu offers what your role allows ("owner" below also means an admin of the project's workspace):

- **People…** — who is on the project. The owner invites by email, changes roles, removes people, and can **transfer ownership** to someone who has joined (the old owner stays on as a collaborator).
- **Rename…** (owner) — changes the name only; its shared links don't change.
- **Move to folder…** (owner) — files it in one of the workspace's folders, or takes it out.
- **Move to workspace…** (owner) — moves it to another workspace you are in. The people on it stay on it; the admins of the workspace it leaves stop seeing it, and the admins of the one it joins start.
- **Archive** (owner) — moves the project to **Archived**, in the sidebar, out of the way. An archived project can't be opened, or edited from a chat, until you **Restore** it; its report and shared links keep working. Anyone working in it is closed out (their last changes are saved).
- **Move to trash…** (owner) — hides the project from everyone but its owner and its workspace's admins, closes out anyone working in it, and stops its report and shared links. It waits in **Trash** for **30 days**: **Restore** brings it back as it was, links and all. After 30 days it is deleted for good.
- **Leave project…** (anyone but the owner) — takes you off the project. The owner can add you again. An owner who wants to leave transfers ownership first.

On a phone the list shows each open project's report; manage projects from a computer.

## Workspaces

Every project belongs to a **workspace**. The sidebar on the home page lists yours; click one to see its projects:

- **Personal** — yours alone. Share a project from here by adding people to that project.
- A **team workspace** — for a team's projects. Start one with **New team workspace…** in the sidebar.
- **Shared with me** — projects you were added to in a workspace you aren't in.

In a team workspace there are two roles:

- An **admin** sees and manages **every** project in the workspace, whether or not they were added to it, and manages who is in the workspace. A project an admin isn't on shows who owns it.
- A **member** can start projects in the workspace and sees **only the projects they are added to**. Being in the workspace does not show them anyone else's.

**Workspace settings** (at the foot of the sidebar) is where an admin renames the workspace, adds people by email as admin or member, changes roles, removes people, and renames or removes its **folders**. An admin makes a folder with **New folder** on the workspace's page. Removing someone takes them off the workspace's projects, and the projects they own pass to the admin who removed them. Anyone can **leave** a team workspace, except its only admin, and except while they still own projects there (transfer or move those first). An empty team workspace can be deleted.

Transferring a project from your Personal workspace to someone else moves it to *their* Personal workspace. In a team workspace it stays where it is.

## Keeping in sync (turn-based, per version)

Modelling is deliberative, so collaboration is **turn-based**, not live, and it works **one version at a time**:

- **Publish** a version to make it visible to the project.
- **Get latest** on a version when the shared copy has moved ahead (the version shows an "Updates" badge).
- A version a collaborator published that you don't have yet shows as a faint **ghost** — click it to **add it to your workspace**.

Each version on the tree shows its state at a glance (Local, Shared, changes to publish, Updates, or Diverged). Coordinate with collaborators so you're not editing the same version at once.

## Members and roles

The project owner manages who can access a shared project:

- **Owner** — controls membership, renames, files, moves, archives and can move the project to the trash. An admin of the project's workspace can do the same.
- **Collaborator** — can change the model.

Invite someone by **email** from **People** (in a project's **⋯** menu on Your projects, or in the Versions view). They get an account the first time they sign in, then the project appears in their list. (Until you publish a version, a collaborator who opens the project sees nothing yet.)

## From a terminal

Someone on the project can fetch it without the app: `latris sync login --email you@example.com` (a code is emailed; run it again with `--code`), then `latris sync clone "Project name"`. `latris sync projects` lists the projects the account can open. The folder that arrives is the whole project, with every published version and milestone. This is how a developer gets a model to run from a script: see **Using a Model Elsewhere**.

The folder holds the project's files, not its data, which is kept outside them. When the project's data is kept with Latris, `latris data pull` fetches it and `latris data push` sends what you have added, with nothing to set up: being signed in is enough. Each asks for a short-lived pass to that project's data alone, renews it when it runs out, and saves nothing on your machine. If the command says you aren't signed in, run `latris sync login` again; if it says you aren't a member, ask the project's owner to add you. A project whose data is kept somewhere else (a shared drive, a bucket of your own) is reached as **Data Workspace** describes, with your own keys.

## Report link

Under **People**, the owner can turn on a **report link**: a read-only web page of the project's report (with its diagram) that anyone with the link can open — no account needed, and it isn't indexed by search engines. Pick which report pack it shows; the page has a contents list beside it (at the top on a phone). It's off by default. Turning it off and on again issues a new link, so an old one stops working.

## Models made in a chat

If you build a model with an AI chat (using the Latris connector), it starts **unsaved** and expires 30 days after its last edit. The AI gives you two links to it, and anyone you pass them to can open them without an account: the **interactive model** (follow a link to its sources, trace what a change does, and try other values where the model has numbers) and the **report** (the whole model written out). Each page links to the other. A model of several types (a loop map with a simulation and a scorecard, say) has one interactive view of each, with a strip at the top of the page to move between them. Ask the AI to save it: it gives you a one-time link that adds the model to your account (sign in with just your email). Saved models appear in your project list, and the chat can keep editing them.

## Reconciling a diverged version

If you and a collaborator both change the **same version** before sharing, it **diverges** — the version shows a "Diverged" badge. Click **Reconcile** to see what changed on the shared copy side by side, then **keep one line**. The line you don't keep is preserved as an **archived** version (turn on "Show archived versions" to see it) — nothing is ever deleted. Coordinate with the other person so divergence stays rare.

## One server per project

A shared project remembers which server it belongs to. Don't share the same project against two different servers (e.g. a local test server and the hosted one) — that crosses wires and sync will fail.
