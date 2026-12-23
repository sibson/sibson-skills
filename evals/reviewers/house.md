## House review checks

Ask each question of the diff. Report findings as `file:line — problem`, with no fix proposed.

- Can a reader tell why each cast, assert, overload, override, path tweak or new constant is there? Code added only to quiet the type checker obscures behaviour. Example: a test asserts values are not None although the lines above already check that.

- Does each name and condition say what it means at the call site? The reader should not have to decode it. Example: `if box is not None` where the question being asked is whether anything changed, or a timeout constant naming neither unit nor server.

- Could the stdlib, a dependency or existing repo code do this, or could it be plainly simpler? Hand-rolled machinery is more to read and maintain. Example: a custom leading-integer parser where argparse might have a native way.

- Can the intended reader follow each sentence and message on first reading? Awkward, passive, verbose or jargon-heavy wording loses them. Example: "allows each pixel that far from the image" in a usage guide.

- Does each new function, helper or hoisted wrapper earn its place? Extra call chains cost the reader. Example: a loose function computing a scale factor that belongs inline or on the class using it.

- Is each added fact in the file whose job it is, and needed at all? Misplaced or repeated text goes unmaintained. Example: release process or PR-filing rules added to the agent instructions file.

- Which failure, cancel, ordering or invalid-input path is unhandled, and is the logic handled and tested by the component that owns it? Example: a pending deferred dropped on disconnect without its errback firing.

- Is anything here redundant, left over or unrelated to the change? It pollutes the diff. Example: a guard for a case that already raises elsewhere, or reformatting of an untouched signature.

- Is every stated behaviour or assumed bound true? Check it against the code. Example: docs saying each new connection starts the pointer at (0, 0), when the server may hold it elsewhere.
