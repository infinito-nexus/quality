# What each rule wants and how a finding is ended

Made by `make explanations` from the rule catalogue of quality, so a change made here is lost.

An open finding of a private rule shows strangers a weakness, so only the people the code belongs to may read it.

| Rule | Weight | Private | What it wants | How a finding is ended |
| --- | --- | --- | --- | --- |
| `architecture.cycle` | medium | no | Two parts of the program never need each other in a circle. | Take what both need into a third part, so that the circle opens. |
| `architecture.layer` | medium | no | Each part of the program uses only the parts its own plan allows. | Move the code to where the plan allows it, or let the owner of the plan change .quality/architecture.yml. |
| `clean.clones` | medium | no | The same piece of program is written only once. | Keep one copy and use it in both places. |
| `clean.comment` | low | no | The code speaks for itself, and only a few kinds of comments stay. | Delete the comment, or rename things so that nobody needs it. |
| `clean.complexity` | medium | no | A function takes few enough paths to be understood and tested. | Split the function into smaller ones. |
| `clean.default-value` | medium | no | A missing setting stops the program with a clear message instead of being guessed. | Drop the guessed value and report which setting is missing and where to set it. |
| `clean.duplicate-id` | medium | no | The number of a user or group is written in one place only. | Define it once and read it from there. |
| `clean.duplicate-port` | medium | no | A network port is written in one place only. | Define it once and read it from there. |
| `clean.em-dash` | medium | no | Texts do without the long dash. | Write a colon, a semicolon or a comma in its place. |
| `clean.embedded-code` | medium | no | A program is a file that tools can check, not a text inside another program. | Move the program into a file of its own and call it. |
| `clean.file-lines` | medium | no | A file stays short enough to be read in one go. | Split the file by topic. |
| `clean.folder-items` | medium | no | A folder holds only so many entries that a reader finds what they look for. | Sort the entries into subfolders by topic. |
| `clean.function-length` | medium | no | A function is short enough to be read at a glance. | Split the function into steps with names of their own. |
| `clean.inline-handler` | medium | no | What a button does is described in a script file, not in the page. | Bind the action from a .js file and drop the attribute from the page. |
| `clean.inline-script` | medium | no | A longer script lies in a file of its own, not inside a page. | Move the script into its own file and load it from the page. |
| `clean.inline-shell-logic` | medium | no | Longer shell logic of an automatic run lies in a script that can be tested. | Move the logic into a script file and call it from the step. |
| `clean.inline-shell-script` | medium | no | A shell script lies in a file of its own, not inside a settings file. | Move the script into its own file and let the task run it. |
| `clean.inline-sql` | medium | no | A database query lies in a file of its own or is built by a library made for it. | Move the query into a .sql file or use a query builder. |
| `clean.inline-style` | medium | no | Looks are described in a style file, not inside a page. | Move the style into a .css file. |
| `clean.line-reference` | low | no | A link names a file or a heading, since line numbers move with every edit. | Link the file or a heading of it. |
| `clean.markdown-broken-link` | medium | no | Every link in a document leads to something that exists. | Correct the link or remove it. |
| `clean.markdown-unlinked-path` | low | no | A document that names a folder with a start page also links it. | Turn the name into a link. |
| `clean.parameters` | medium | no | A function asks its caller for only a few values. | Join values that belong together, or split the function. |
| `clean.prefix-groups` | medium | no | Files that belong together lie in a folder of their own instead of sharing the start of their name. | Make a folder with that name and move the files into it. |
| `clean.private-use-char` | medium | no | Texts hold only characters every device can show. | Replace the character with a common one or a picture. |
| `clean.refused-waiver` | high | yes | Some rules allow no exception. | Repair what the rule reports and delete the exception. |
| `clean.self-path-reference` | low | no | A file does not repeat where it lies, since that turns wrong when it moves. | Delete the path, or let the program find it out. |
| `clean.static-template` | low | no | Only a file that is filled in at setup counts as a template. | Move the file to the plain files and copy it as it is. |
| `clean.todo-without-link` | low | no | A note about open work leads to the place where that work is tracked. | Do the work now, or add the link to its issue. |
| `clean.tool-pragma` | medium | no | Whoever switches off a check says why, in the one form quality reads. | Repair what the check reports, or write a nocheck comment with the reason. |
| `clean.unreachable-url` | medium | no | Every link to the internet still leads somewhere. | Correct the address or remove the link. |
| `clean.unused-nocheck` | medium | no | A note that silences a check stands only where there is something to silence. | Delete the note. |
| `coding.all-imported-name` | low | no | A package lists only what it defines itself. | Delete the entry from the list. |
| `coding.apt-no-retries` | low | no | Building a container survives a short failure of a download server. | Let the command try again up to three times. |
| `coding.compose-bare-dollar` | low | no | A dollar sign that means itself is written twice. | Write $$ in its place. |
| `coding.compose-bind-missing` | medium | no | A container gets only files that exist. Otherwise it starts with an empty folder in their place. | Correct the path, or name the file as one that is made later. |
| `coding.compose-build-host-network` | medium | no | The setup of the containers asks for nothing that newer Docker versions refuse. | Drop the setting, or build with docker build. |
| `coding.compose-override-undefined` | medium | no | An addition to a service belongs to a service that exists. | Define the service, or drop the addition. |
| `coding.conflict-marker` | high | no | Two versions of a file are joined completely before they are saved. | Decide between the two versions and delete the marks. |
| `coding.css-split-var-fallback` | medium | no | A replacement value in a style file is complete. Otherwise browsers ignore the line. | Move the last value inside the bracket. |
| `coding.css-vendor-pseudo-list` | medium | no | A style for one browser does not switch off the same style in the others. | Give the browser's own part a rule of its own. |
| `coding.distro-codename-tag` | low | no | A system version is named so exactly that it stays the same. | Name the full version. |
| `coding.dnf-no-assume-yes` | medium | no | An automatic setup never waits for an answer nobody gives. | Add -y to the command. |
| `coding.dockerfile` | medium | no | The building plan of a container follows the known good practice. | Follow the advice for the number behind the finding. |
| `coding.dockerfile-arg-scope` | medium | no | A building plan declares each value before it uses it. Otherwise the build fails. | Declare the value above the first FROM. |
| `coding.dockerfile-syntax-directive` | low | no | Building a container loads no further building tool from the internet. | Delete the line that names it. |
| `coding.download-no-retry` | low | no | A download survives a short failure of the network. | Let the command try again a few times. |
| `coding.empty-except` | medium | no | An error is handled or shown, never swallowed. | Handle the error, or let the program stop with it. |
| `coding.env-empty-fallback` | low | no | A missing setting is noticed instead of becoming an empty text. | Demand the setting, or handle the empty text. |
| `coding.env-file-syntax` | medium | no | A settings file is read the same way by every program. | Write KEY=value without blanks and put the comment above it. |
| `coding.env-unquoted-words` | low | no | A setting with several words is read as one. | Join the words with a comma. |
| `coding.env-value-whitespace` | low | no | A setting holds no blank by accident. | Delete the blanks around the = and at the end of the line. |
| `coding.implicit-namespace` | low | no | A folder of Python files says that it is a package. | Add an empty __init__.py to the folder. |
| `coding.import-both-forms` | low | no | A file takes in another part in one way only. | Choose one of the two forms. |
| `coding.import-order` | low | no | The list of used parts at the top of a file is sorted. | Let the sorting tool of the project run. |
| `coding.jinja-leaked-expression` | medium | no | A template shows filled-in values, never pieces of its own code. | Put the piece back into its tag. |
| `coding.make-missing-target` | medium | no | A command calls only steps that exist. | Correct the name of the step. |
| `coding.make-phony` | low | no | A step that makes no file says so, so that a file of the same name cannot stop it. | Add the step to .PHONY, or remove a name that has no step. |
| `coding.mixed-tuple-return` | medium | no | A function always answers in the same form. Otherwise its caller fails now and then. | Return the same number of values on every path. |
| `coding.parse-incomplete` | high | no | A changed file can be read in full, so that no rule misses a part of it. | Repair the place, or note the gap of the reader for this one path with a reason. |
| `coding.playwright-ignored-timeout` | low | no | A test that means to wait really waits. | Use the call that waits, or drop the time that is ignored. |
| `coding.python-shebang` | low | no | A script names the Python it runs with in the one common way. | Write the first line the finding names. |
| `coding.sh-pipefail` | medium | no | A script is run by the shell it was written for. | Run it with bash. |
| `coding.shell-lint` | medium | no | Shell scripts avoid the known traps that shellcheck lists. | Follow the advice for the number behind the finding. |
| `coding.shell-not-executable` | medium | no | A script that is called by its name may also be started. | Mark the file as executable and save that. |
| `coding.shell-or-true` | medium | no | A failed command is noticed. | Handle the failure, or let it stop the script. |
| `coding.structural` | medium | no | The code avoids patterns that are known to go wrong in its language. | Follow the message behind the finding. |
| `coding.syntax-error` | high | no | A file can be read by its own language. Otherwise it does not run at all. | Repair the place the finding names. |
| `coding.timeout-foreground` | low | no | A command with a time limit can still be stopped by hand. | Add --foreground. |
| `coding.undefined-name` | high | no | Everything a program names also exists. Otherwise it stops when it gets there. | Correct the name or add what is missing. |
| `coding.unused-global` | low | no | A file keeps no value that nobody uses. | Delete the value, or list it as one for others. |
| `coding.unused-import` | medium | no | A file takes in only the parts it uses. | Delete the line that takes in the unused part. |
| `coding.unused-local` | low | no | A program keeps no value that nobody uses. | Delete the value, or use it. |
| `coding.workflow-caller-rights` | medium | no | An automatic run gives its parts the rights they ask for. Otherwise GitHub starts none of them. | Give the missing right, or let the part ask for less. |
| `coding.workflow-cancel-always` | low | no | An automatic run that a person cancels really ends. | Use !cancelled() in place of always(). |
| `coding.workflow-input-undocumented` | low | no | Every secret and setting of an automatic run is described, so that a missing one is noticed. | Name it on the page that describes the run. |
| `coding.workflow-lint` | medium | yes | The files of the automatic runs on GitHub are valid. | Follow the message of actionlint behind the finding. |
| `coding.workflow-missing-file` | medium | no | An automatic run calls only files that exist. | Correct the path or add the file. |
| `coding.workflow-runner-latest` | medium | no | Automatic runs use a fixed version of their machine, so that they do not change overnight. | Name the version of the machine. |
| `coding.workflow-timeout` | low | no | An automatic run ends by its own limit before GitHub cuts it off. | Set a limit of at most 355 minutes. |
| `convention.branch-name` | low | no | The name of a working copy says what kind of work it holds. | Rename it to a prefix the rule lists and a short topic. |
| `convention.changelog-archive-list` | low | no | Every older release can be found from the list of changes. | Name each file of the archive once in the list at the end. |
| `convention.changelog-details-link` | low | no | The page with all points of a release can be found from its entry. | Link the page in the entry. |
| `convention.changelog-details-lost` | medium | no | Each link to a page with details leads somewhere. | Add the page or remove the link. |
| `convention.changelog-group-doubled` | low | no | Each group stands once in a release. | Move the points into the first one. |
| `convention.changelog-group-empty` | low | no | A group is named only where it has something to say. | Remove the line of the empty group. |
| `convention.changelog-group-form` | low | no | The changes are sorted into the same groups in every release. | Write the line of the group as the finding shows. |
| `convention.changelog-group-order` | low | no | What matters most stands first, and always in the same place. | Move the group to its place. |
| `convention.changelog-jump` | low | no | A reader sees the old and the new version of each updated part. | Write the name, the old version and the new one. |
| `convention.changelog-length` | low | no | The list of changes shows the newest releases and stays short. | Move the older releases into the archive. |
| `convention.changelog-people` | low | no | Everybody who made a release is named. | End the entry with the people and what they did. |
| `convention.changelog-person-link` | low | no | Each named person can be reached. | Write the name as a link to a website or an account. |
| `convention.changelog-points` | low | no | A release can be read in a minute. | Keep the most important points and link a page with all of them. |
| `convention.changelog-release-lost` | medium | no | No release disappears from the history. | Bring its entry or its file in the archive back. |
| `convention.changelog-sentence` | low | no | One sentence says what a release means for its reader. | Start the entry with that sentence. |
| `convention.changelog-start` | low | no | The project says from which release on its list of changes has the new form. | Write the version of the next release into the settings file. |
| `convention.changelog-start-raised` | medium | no | A release that was judged once stays judged. | Set the version back and repair the entry instead. |
| `convention.claude-settings-order` | low | no | The lists in the settings of the agent are sorted. | Sort the list. |
| `convention.docs-only-documents` | low | no | The folder for documents holds only documents and their pictures. | Move the script to where scripts lie. |
| `convention.env-comment-lines` | low | no | Each setting is explained in one line above it. | Keep one line per setting and move the rest to the top of the file. |
| `convention.env-key-order` | low | no | The settings in a file are sorted by name. | Move the setting to its place. |
| `convention.make-comment-schema` | low | no | Each step of a Makefile says in one line what it does. | Write that line directly above the step, in the form the rule names. |
| `convention.make-target-order` | low | no | The steps in a Makefile are sorted by name. | Move the step to its place. |
| `convention.own-ruff` | medium | no | The code follows the settings the project chose for itself. | Follow the message for the code behind the finding. |
| `convention.package-changelog` | low | no | All lists of changes name the same releases. | Add the missing release, or delete the one nobody published. |
| `convention.readme-author` | low | no | A reader sees who made the project and how to reach them. | Write the name as a link to a website. |
| `convention.readme-badge-count` | low | no | Only the few badges that matter stand at the top. | Keep licence, tests, release and package and remove the others. |
| `convention.readme-badge-donation` | low | no | The top of the page is about the project, not about money. | Move the badge into a section of its own. |
| `convention.readme-badge-missing` | low | no | What the project has, such as tests or a release, is shown at the top. | Add the badge the finding names. |
| `convention.readme-diagram` | low | no | A diagram shows how the thing works. | Draw one in a mermaid block. |
| `convention.readme-diagram-size` | low | no | The diagram on the start page can be taken in at a glance. | Join some boxes and move the full picture into the documents. |
| `convention.readme-heading-emoji` | low | no | Each section is found quickly by its small picture. | Put a fitting emoji in front of the heading. |
| `convention.readme-length` | low | no | The start page stays short enough to be read. | Move the details into the documents and link them. |
| `convention.readme-licence-link` | low | no | The licence can be read with one click. | Link its name to the licence file. |
| `convention.readme-licence-name` | medium | no | The start page and the licence file name the same licence. | Write the name the licence file starts with. |
| `convention.readme-list` | low | no | Several things of one kind stand in a list or a table. | Turn the paragraph that names them into one. |
| `convention.readme-paragraph` | low | no | Each paragraph is short enough to be read at once. | Split it or shorten it. |
| `convention.readme-picture` | low | no | The start page of a project shows a picture, so a visitor sees at once what it is about. | Add a picture that lies in the project and describe it in a few words. |
| `convention.readme-quick-start` | low | no | A visitor can try the project with a few commands. | Keep the shortest way and move the others into the documents. |
| `convention.readme-quick-start-reason` | low | no | A project without a quick start says why it has none. | Write the reason behind the setting. |
| `convention.readme-section-doubled` | low | no | Each question is answered in one place. | Join both sections below one heading. |
| `convention.readme-section-missing` | low | no | Each start page answers the same questions, from what it is to its licence. | Add the section the finding names. |
| `convention.readme-section-order` | low | no | The sections stand in the same order in every project. | Move the section to its place. |
| `convention.readme-sentence` | low | no | One sentence below the name says what the project does for its reader. | Write that one sentence and move the rest into the first section. |
| `convention.requirement-state` | low | no | A requirement shows what is done and what is open. | Add the section with a box for each criterion. |
| `convention.test-file-location` | low | no | Tests lie where the test run looks for them. | Move the file into the folder for tests. |
| `convention.test-file-prefix` | low | no | The name of a file shows whether it is a test or a helper of one. | Start the name with test_ or with an underscore. |
| `convention.upper-case-readme` | low | no | The start page of a folder is spelled as everybody looks for it. | Rename it to README.md or TODO.md in capitals. |
| `convention.workflow-dispatch-name` | low | no | The name of a run fits into the menu where a person starts it. | Shorten the name and say more in the title of the run. |
| `convention.workflow-file-prefix` | low | no | The name of the file says what starts the automatic run. | Rename the file, or mark its scheduled runs as the rule says. |
| `convention.workflow-step-name` | low | no | Each step of an automatic run is easy to find in its log. | Start the name with an emoji and keep it on one line. |
| `legal.credit-link-mismatch` | medium | no | Everybody who is thanked is linked to the right address. | Correct the link. |
| `legal.dependency-license` | critical | no | Every used library has a licence that fits the one of the project. | Replace the library, or let a person who knows licences decide. |
| `legal.external-request` | medium | no | Visitors of a page are not sent to other companies without notice. | Serve the file from the own server, or let a person who knows data protection decide. |
| `legal.foreign-copyright` | medium | no | Whoever wrote a part that was taken over is named. | Keep the notice and name the author in NOTICE. |
| `legal.foreign-origin` | critical | no | No text under a licence that does not fit gets into the project. | Remove the foreign part, or let a person who knows licences decide. |
| `legal.license-declared` | high | no | The project says once and clearly under which licence it may be used. | The owner chooses the licence, then every place names the same one. |
| `legal.reuse` | medium | no | Each file says who wrote it and under which licence, since this project promised that. | Add the two lines, or a .license file beside it. |
| `legal.vendored-license` | critical | no | Code taken from others keeps its licence beside it. | Let a person who knows licences say whether the code may stay, then add its licence text; else remove it. |
| `repo.agents.branch-lock` | high | yes | Only named accounts change a branch or a released version. | A person with rights on GitHub locks it, or the exception is named with a reason. |
| `repo.agents.guide` | medium | yes | Agents that work here read the same basic rules everywhere. | Let quality write the common part and save it. |
| `repo.agents.labels` | low | yes | The labels of the work of agents say the same in every project. | A person with rights on GitHub adds the missing label. |
| `repo.agents.open-secret` | high | yes | A secret is readable only where it is needed. | A person with rights on GitHub moves it into an environment, or names it with the reason. |
| `repo.agents.push-rules` | high | yes | An agent asks before it publishes, takes over or releases something, and in the cloud it can save its own work. | Put the command under the ones that need a question, or take the command that saves its work off that list. |
| `repo.bots.automerge-gate` | high | yes | Nothing is taken over automatically without the yes of the operator. | Let the step check who gave the yes. An approval of somebody else is removed. |
| `repo.bots.codeql-languages` | medium | yes | The security check of GitHub reads every language of the project. | List exactly the languages the project holds. |
| `repo.bots.config-drift` | low | yes | The settings of a helper are the ones quality makes. | Let quality write the file again and save it. |
| `repo.bots.dependabot-coverage` | low | yes | Every list of used libraries is watched for updates. | Add its folder and kind to .github/dependabot.yml. |
| `repo.bots.environment-policy` | high | yes | Secrets for a release are given only to the branches and versions meant for it. | A person with rights on GitHub limits the environment. |
| `repo.bots.merge-pin` | high | yes | Only what the operator saw and approved is taken over. | Tie the step to the approved state and to the required checks. |
| `repo.bots.merge-signature` | high | yes | Only changes with a proven author are taken over. | Let the step ask GitHub for the signature and stop without one. |
| `repo.bots.missing-config` | medium | yes | The helpers that watch the project are set up. | Let quality write the missing file, or name an owner in CODEOWNERS. |
| `repo.bots.missing-evidence` | medium | yes | The helpers that watch the project really run. | A person with rights on GitHub looks why the helper left no result and switches it on. |
| `repo.bots.setting-off` | high | yes | The protections GitHub offers are switched on. | A person with rights on GitHub switches the setting on. |
| `repo.bots.workflow-owner` | high | yes | Nobody changes the automatic runs without the operator. | Name the operator for that folder in CODEOWNERS. |
| `repo.skills.form` | medium | no | A skill for agents has the form agents can load. | Correct the point the finding names in SKILL.md. |
| `repo.skills.place` | medium | no | A skill lies in one place and has a name no other project uses. | Move it to skills/ and set the common start of the names in .quality/skills.yml. |
| `repo.tool-config-drift` | medium | no | The settings of the checking tools are the ones quality makes. | Let quality write the file again and save it. |
| `security.apt-stale-lists` | low | yes | A container is built from the current list of packages. | Delete the old lists first and leave the check of their date on. |
| `security.binary-code` | high | yes | A code file holds readable text only. | Replace it with the source as text. |
| `security.deprecated-http-header` | medium | yes | The web server uses the protection browsers know today. | Replace the old header with a Content-Security-Policy. |
| `security.eval-exec` | critical | yes | The program runs no text that somebody else can shape. | Replace the call with one that only reads data. |
| `security.oversized-code` | high | yes | Every changed code file is small enough to be checked. | Split the file, or move data out of it. |
| `security.partial-scan` | high | yes | A changed file is read in full by the security check. | Repair the place, or note the gap for this one path with a reason. |
| `security.python-encoding` | high | yes | A file shows a reader the same text the computer runs. | Save the file as UTF-8 and delete the line that names another encoding. |
| `security.secret` | critical | yes | No password or key lies in the project, not even in an old version. | The owner of the key makes it invalid at once and creates a new one. Deleting the line alone does not help. |
| `security.shell-exec` | critical | yes | No text from outside becomes a command. | Pass the command and its values as a list, without a shell between them. |
| `security.static-analysis` | high | yes | The code avoids patterns attackers are known to use. | A developer reads the place and repairs it, or notes with a reason why it is safe. |
| `security.sudo-preserve-env` | high | yes | A command with more rights gets only the settings it needs. | Name the settings one by one. |
| `security.temp-path` | medium | yes | Temporary files get a name nobody can guess. | Let the system make the temporary file. |
| `security.tls-disabled` | critical | yes | The program checks whom it talks to on the network. | Switch the check of certificates on again and give the program the right certificate. |
| `security.uncounted-line-break` | high | yes | No code hides behind an unusual line break. | Save the file with common line ends. |
| `security.unread-python` | high | yes | Every changed Python file can be checked. | Repair the file as the finding says, so that the check can read it. |
| `security.unverified-download` | high | yes | A program from the internet is checked before it runs. | Save it as a file and compare its checksum first. |
| `security.vulnerable-dependency` | high | yes | No used library has a known weakness. | Update the library to a version without it. Without such a version, replace it or limit its use. |
| `security.vulnerable-image` | high | yes | No package in a container has a known weakness. | Build the container anew on a current base, or update the package. |
| `security.workflow-fork-checkout` | high | yes | Code of strangers never runs beside the secrets of the project. | Let the run read the project's own state, or run without secrets. |
| `test.declares-inputs` | high | no | A test names the files it depends on, so that it runs when they change. | Add the files the finding names, or follow the message of passledger. |
| `test.empty-test-file` | medium | no | A test file holds a test. | Add the test, or name the file as a helper. |
| `test.fixture-copy` | medium | no | Test data does not repeat a file that already lies in the project. | Let the test read the file itself. |
| `test.presence-assertion` | low | no | A test tries what a file does, not which words it holds. | Delete the line, or check the result of a run. |
| `test.text-presence` | medium | no | A test tries what a file does, not which words it holds. | Run or read the file in the test and check the result. |
| `test.value-pinning` | medium | no | A test checks a rule, not a copy of the settings. | Check what must always hold in place of the value of today. |
| `ux.button-states` | medium | no | A button shows when the pointer or the keyboard is on it. | Add both looks to the style. |
| `ux.cli-message` | low | no | An error message says what to do next. | Name the real cause and the next step. |
| `ux.control-height` | low | no | Buttons and fields beside each other have the same height. | Use the common height. |
| `ux.icon-only-control` | medium | no | A button with only a picture has a name a screen reader can say. | Add a label that says what the button does. |
| `ux.raw-value` | low | no | Sizes and colours come from the common set of the design. | Use the value of the set. |
| `ux.symbol-word` | low | no | A button uses the known symbol where there is one. | Use the symbol and show the word when the pointer rests on it. |
| `version.dockerfile-pip-pin` | low | no | The versions of used libraries stand where the update helper sees them. | Move the version into a requirements file. |
| `version.duplicate-literal` | low | no | One version is written in one place only. | Keep one place and read it from there. |
| `version.image-missing` | high | no | The named version of a container can still be downloaded. | Name a version that exists. |
| `version.image-pin-class` | medium | no | A container names the exact version it is built on. | Name the version or the checksum. |
| `version.spot-drift` | medium | no | A version that is named in several places is the same everywhere. | Take the version over from the place that leads. |
| `version.spot-literal` | medium | no | A version is written once and calculated everywhere else. | Read it from the place that leads. |
| `version.unwatched-pin` | medium | no | Every fixed version is watched for updates. | Add its folder to .github/dependabot.yml, or note the exception in .quality/pins.yml. |
| `version.waiver-placement` | low | no | A note for an exception stands at the version it is meant for. | Move the note directly above that line, or delete it. |
