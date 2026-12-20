import ast
import textwrap


class AnswerGenerator:
    """
    Repository-agnostic deterministic answer generator.

    Responsibilities:
    - Explain the highest-ranked retrieved implementation.
    - Use AST analysis to describe behavior at a high level.
    - Include retrieval evidence.
    - Include code-graph relationships when available.
    - Show related implementations when useful.

    Important:
    The AnswerGenerator does NOT re-rank retrieval results.
    HybridRetriever is responsible for ranking.
    """

    # Low-level / language utility calls that should normally not appear
    # directly in natural-language explanations.
    IGNORED_CALLS = {
        # Exceptions
        "RuntimeError",
        "ValueError",
        "TypeError",
        "KeyError",
        "AssertionError",
        "Exception",
        "NotImplementedError",

        # Python utilities
        "isinstance",
        "getattr",
        "setattr",
        "hasattr",
        "len",
        "dict",
        "tuple",
        "list",
        "str",
        "int",
        "bool",
        "cast",
        "t.cast",

        # Collection/string helpers
        "pop",
        "set",
        "get",
        "update",
        "upper",
        "lower",
        "add",
    }

    # ================================================================
    # Main generation
    # ================================================================

    def generate(self, query, context):
        results = context.get("results", [])
        documents = {
            (document["qualified_name"], document.get("file"), document.get("line")): document
            for document in context.get("documents", [])
        }
        documents_by_name = {
            document["qualified_name"]: document for document in documents.values()
        }
        enriched_results = []
        for result in results:
            name = result.get("qualified_name")
            location = (name, result.get("file"), result.get("line"))
            document = documents.get(location) or documents_by_name.get(name, {})
            enriched_results.append({
                "code": document.get("text", ""),
                "graph_relationships": document.get("relationships", []),
                **result,
            })
        results = enriched_results

        if not results:
            return (
                "I could not find a sufficiently relevant implementation "
                "in the indexed repository."
            )

        # IMPORTANT:
        # ContextBuilder preserves HybridRetriever ordering.
        # The first result is therefore the primary implementation.
        primary = self._choose_key_implementation(results)

        if not primary:
            return (
                "I could not identify a primary implementation "
                "from the retrieved results."
            )

        lines = []

        lines.append(
            f"Based on the retrieved repository code, the relevant "
            f"implementation path for '{query}' is:"
        )

        lines.append("")

        path = self._build_implementation_path(
            results,
            primary,
        )

        if path:
            lines.append("Implementation path:")

            for item in path:
                lines.append(f"- {item}")

            lines.append("")

        primary_name = primary.get(
            "qualified_name",
            "Unknown",
        )

        primary_file = primary.get(
            "file",
            "unknown",
        )

        primary_line = primary.get(
            "line",
            "?",
        )

        lines.append(
            f"The key implementation is `{primary_name}`."
        )

        lines.append(
            f"It is defined in `{primary_file}` "
            f"at line {primary_line}."
        )

        explanation = self._explain_code(
            primary.get(
                "code",
                "",
            )
        )

        if explanation:
            lines.append("")
            lines.append(explanation)

        structure = self._implementation_structure(
            results,
            primary,
        )

        if structure:
            lines.append("")
            lines.append("Implementation structure:")

            for item in structure:
                lines.append(f"- {item}")

        # ------------------------------------------------------------
        # Graph evidence
        # ------------------------------------------------------------

        relationships = primary.get(
            "graph_relationships",
            [],
        )

        formatted_relationships = []

        for relationship in relationships:
            formatted = self._format_relationship(
                relationship
            )

            if formatted:
                formatted_relationships.append(
                    formatted
                )

        if formatted_relationships:
            lines.append("")
            lines.append("Code graph evidence:")

            for relationship in formatted_relationships[:8]:
                lines.append(
                    f"- {relationship}"
                )

        # ------------------------------------------------------------
        # Retrieval evidence
        # ------------------------------------------------------------

        lines.append("")
        lines.append(
            "Why CodebaseBrain selected this result:"
        )

        evidence = primary.get(
            "evidence",
            {},
        )

        for source in (
            "bm25",
            "semantic",
            "graph",
        ):
            source_evidence = evidence.get(
                source
            )

            if source_evidence:
                rank = source_evidence.get(
                    "rank"
                )

                if rank is not None:
                    lines.append(
                        f"- {source.upper()} retrieved "
                        f"this result at rank {rank}"
                    )

        identifier = evidence.get(
            "identifier"
        )

        if identifier:
            score = identifier.get(
                "score",
                0,
            )

            if score > 0:
                lines.append(
                    f"- Exact identifier evidence "
                    f"(score: {score:.2f})"
                )

        # ------------------------------------------------------------
        # Related implementations
        # ------------------------------------------------------------

        related = self._related_implementations(
            results,
            primary,
        )

        if related:
            lines.append("")
            lines.append(
                "Other relevant implementations:"
            )

            for item in related:
                lines.append(
                    f"- `{item['qualified_name']}` — "
                    f"{item['file']}:{item['line']}"
                )

        # ------------------------------------------------------------
        # Source code
        # ------------------------------------------------------------

        lines.append("")
        lines.append(
            "Primary retrieved code:"
        )

        lines.append(
            "```python"
        )

        lines.append(
            primary.get(
                "code",
                "",
            ).rstrip()
        )

        lines.append(
            "```"
        )

        return "\n".join(lines)

    # ================================================================
    # Implementation selection
    # ================================================================

    def _choose_key_implementation(
        self,
        results,
    ):
        """
        Select the most useful implementation from the retrieved results.

        HybridRetriever determines retrieval relevance. This method only
        resolves an important code-intelligence ambiguity: an abstract
        interface method should not be presented as the concrete
        implementation when a concrete implementation of the same method
        was also retrieved.

        Preference order:
        1. A concrete implementation explicitly targeted by the graph.
        2. A concrete implementation of the same method.
        3. The original top-ranked result.

        This is not a general-purpose re-ranker. It is an implementation
        resolution step used to distinguish contracts from implementations.
        """

        if not results:
            return {}

        primary = results[0]
        primary_name = primary.get("qualified_name", "")
        primary_method = primary_name.split(".")[-1] if primary_name else ""

        # If the top result is already concrete, preserve HybridRetriever's
        # ranking exactly.
        if not self._is_not_implemented(primary.get("code", "")):
            return primary

        # The top result is an abstract contract. Look for an explicit
        # graph-linked implementation first.
        graph_targets = []
        for relationship in primary.get("graph_relationships", []):
            if not isinstance(relationship, dict):
                continue

            rel_type = str(
                relationship.get("type", "")
            ).upper()

            if rel_type != "INHERITS_METHOD":
                continue

            source = relationship.get("source", "")
            target = relationship.get("target", "")

            if source == primary_name and target:
                graph_targets.append(target)

        for target in graph_targets:
            for result in results:
                if result.get("qualified_name") != target:
                    continue

                if not self._is_not_implemented(
                    result.get("code", "")
                ):
                    return result

        # Fall back to a concrete implementation of the same method.
        if primary_method:
            for result in results[1:]:
                name = result.get("qualified_name", "")
                if not name:
                    continue

                if name.split(".")[-1] != primary_method:
                    continue

                if not self._is_not_implemented(
                    result.get("code", "")
                ):
                    return result

        # If no concrete implementation was retrieved, keep the original
        # result and let the answer explicitly describe it as a contract.
        return primary

    # ================================================================
    # Implementation path
    # ================================================================

    def _build_implementation_path(
        self,
        results,
        primary,
    ):
        path = []

        primary_name = primary.get(
            "qualified_name",
            "",
        )

        code = primary.get(
            "code",
            "",
        )

        action = self._infer_primary_action(
            primary_name
        )

        if action:
            path.append(
                f"`{primary_name}` implements "
                f"the `{action}` operation"
            )
        else:
            path.append(
                f"`{primary_name}` contains the "
                f"main implementation logic"
            )

        operations = (
            self._extract_semantic_operations(
                code
            )
        )

        for operation in operations:
            if operation not in path:
                path.append(operation)

        return path

    # ================================================================
    # Action inference
    # ================================================================

    def _infer_primary_action(
        self,
        qualified_name,
    ):
        if not qualified_name:
            return ""

        method_name = qualified_name.split(
            "."
        )[-1]

        words = []
        current = ""

        for char in method_name:
            if char == "_":
                if current:
                    words.append(
                        current
                    )

                current = ""

            else:
                current += char

        if current:
            words.append(
                current
            )

        return " ".join(words)

    # ================================================================
    # Semantic AST analysis
    # ================================================================

    def _extract_semantic_operations(
        self,
        code,
    ):
        """
        Convert AST patterns into high-level semantic operations.

        Avoid translating low-level implementation details such as:

            options.pop()
            item.upper()
            self.url_map.add()
            _endpoint_from_view_func()

        directly into prose.

        Instead, recognize higher-level operations such as:

            determines endpoint and methods
            creates and registers URL rule
            associates endpoint with view function
        """

        if not code:
            return []

        try:
            tree = ast.parse(
                textwrap.dedent(code)
            )

        except SyntaxError:
            return []

        operations = []

        source_text = textwrap.dedent(
            code
        )

        # ============================================================
        # REQUEST DISPATCH
        # ============================================================

        if self._contains_call(
            tree,
            {
                "self.ensure_sync",
                "ensure_sync",
            },
        ):
            if (
                "view_functions"
                in source_text
                and "endpoint"
                in source_text
            ):
                operations.append(
                    "It dispatches the request to the "
                    "matched endpoint's view function."
                )

        if (
            "provide_automatic_options" in source_text
            and "req.method" in source_text
            and '"OPTIONS"' in source_text
            and "make_default_options_response" in source_text
        ):
            operations.append(
                "For an OPTIONS request with automatic OPTIONS "
                "support enabled, it returns the default OPTIONS response."
            )

        # ============================================================
        # URL RULE REGISTRATION
        # ============================================================

        has_url_map_add = self._contains_call(
            tree,
            {
                "self.url_map.add",
            },
        )

        has_url_rule_class = self._contains_call(
            tree,
            {
                "self.url_rule_class",
            },
        )

        has_view_function_assignment = (
            self._contains_assignment_containing(
                tree,
                "view_functions",
            )
        )

        has_endpoint_assignment = (
            self._contains_assignment_to(
                tree,
                "endpoint",
            )
        )

        has_methods_assignment = (
            self._contains_assignment_to(
                tree,
                "methods",
            )
        )

        has_endpoint_helper = (
            self._contains_call(
                tree,
                {
                    "_endpoint_from_view_func",
                },
            )
        )

        if (
            has_endpoint_assignment
            or has_endpoint_helper
        ) and has_methods_assignment:

            operations.append(
                "It determines the endpoint and allowed "
                "HTTP methods."
            )

        elif (
            has_endpoint_assignment
            or has_endpoint_helper
        ):

            operations.append(
                "It determines the endpoint used by "
                "the URL rule."
            )

        elif has_methods_assignment:

            operations.append(
                "It determines the allowed HTTP methods."
            )

        if (
            "provide_automatic_options"
            in source_text
            and "required_methods"
            in source_text
            and '"OPTIONS"'
            in source_text
        ):
            operations.append(
                "It enables automatic OPTIONS support "
                "when required."
            )

        if has_url_map_add:
            operations.append(
                "It creates a URL rule and adds it to "
                "the application's URL map."
            )

        elif has_url_rule_class:
            operations.append(
                "It creates a URL rule for the endpoint."
            )

        if has_view_function_assignment:
            operations.append(
                "It associates the endpoint with "
                "the view function."
            )

        if (
            "self.record" in source_text
            and "s.add_url_rule" in source_text
        ):
            operations.append(
                "For a blueprint, it records the URL-rule registration "
                "so the rule can later be applied to the application."
            )

        # ============================================================
        # SESSION SAVING
        # ============================================================

        has_serializer = self._contains_call(
            tree,
            {
                "self.get_signing_serializer",
            },
        )

        has_set_cookie = self._contains_call(
            tree,
            {
                "response.set_cookie",
            },
        )

        has_delete_cookie = self._contains_call(
            tree,
            {
                "response.delete_cookie",
            },
        )

        if (
            has_serializer
            and has_set_cookie
        ):
            operations.append(
                "It serializes the session data and "
                "stores it in a signed cookie."
            )

        if has_delete_cookie:
            operations.append(
                "It removes the session cookie when "
                "the session is empty and modified."
            )

        # ============================================================
        # EXCEPTION HANDLING
        # ============================================================

        has_error_handler_lookup = (
            self._contains_call(
                tree,
                {
                    "self._find_error_handler",
                },
            )
        )

        has_log_exception = (
            self._contains_call(
                tree,
                {
                    "self.log_exception",
                },
            )
        )

        has_finalize_request = (
            self._contains_call(
                tree,
                {
                    "self.finalize_request",
                },
            )
        )

        has_http_exception_handler = (
            self._contains_call(
                tree,
                {
                    "self.handle_http_exception",
                },
            )
        )

        if has_http_exception_handler:
            operations.append(
                "It delegates HTTP exceptions to the "
                "HTTP exception handler."
            )

        if has_error_handler_lookup:
            operations.append(
                "It looks up a registered error handler."
            )

        if has_log_exception:
            operations.append(
                "It logs the unhandled exception."
            )

        if has_finalize_request:
            operations.append(
                "It finalizes the generated response."
            )

        # ============================================================
        # STATIC FILES
        # ============================================================

        has_send_from_directory = (
            self._contains_call(
                tree,
                {
                    "send_from_directory",
                    "flask.send_from_directory",
                },
            )
        )

        if has_send_from_directory:
            operations.append(
                "It serves the requested file from "
                "the configured static directory."
            )

        # ============================================================
        # RESPONSE CREATION
        # ============================================================

        has_make_response = (
            self._contains_call(
                tree,
                {
                    "self.make_response",
                },
            )
        )

        if has_make_response:
            operations.append(
                "It converts the result into a response object."
            )

        # ============================================================
        # RETURN BEHAVIOR
        # ============================================================

        # Only add generic return descriptions when the method has not
        # already been recognized as a higher-level operation. This avoids
        # misleading statements such as saying every dispatch method
        # "returns the result of make_default_options_response()" when that
        # is only an OPTIONS-specific branch.
        recognized_high_level_behavior = bool(operations)

        if not recognized_high_level_behavior:
            return_descriptions = []

            for node in ast.walk(tree):

                if not isinstance(
                    node,
                    ast.Return,
                ):
                    continue

                description = (
                    self._describe_return_expression(
                        node.value
                    )
                )

                if description:
                    return_descriptions.append(
                        description
                    )

            for description in return_descriptions:
                sentence = (
                    f"It returns {description}."
                )

                if sentence not in operations:
                    operations.append(
                        sentence
                    )

        # ============================================================
        # ABSTRACT CONTRACT
        # ============================================================

        if self._is_not_implemented(
            code
        ):
            operations.append(
                "It defines an abstract contract and "
                "raises `NotImplementedError`."
            )

        return self._deduplicate(
            operations
        )

    # ================================================================
    # Code explanation
    # ================================================================

    def _explain_code(
        self,
        code,
    ):
        if not code:
            return ""

        try:
            tree = ast.parse(
                textwrap.dedent(code)
            )

        except SyntaxError:
            return ""

        sections = []

        # ------------------------------------------------------------
        # Documentation
        # ------------------------------------------------------------

        docstring = ast.get_docstring(
            tree,
            clean=True,
        )

        if docstring:
            paragraph = (
                docstring.strip().split(
                    "\n\n",
                    1,
                )[0]
            )

            paragraph = " ".join(
                line.strip()
                for line in paragraph.splitlines()
            )

            if len(paragraph) > 300:
                paragraph = (
                    paragraph[:297]
                    + "..."
                )

            sections.append(
                f"Documentation: {paragraph}"
            )

        # ------------------------------------------------------------
        # Behavioral explanation
        # ------------------------------------------------------------

        behavior = (
            self._extract_semantic_operations(
                code
            )
        )

        behavior = self._deduplicate(
            behavior
        )

        if behavior:
            sections.append(
                "Behavior: "
                + " ".join(
                    behavior
                )
            )

        return "\n".join(
            sections
        )

    # ================================================================
    # Return analysis
    # ================================================================

    def _describe_return_expression(
        self,
        value,
    ):
        if value is None:
            return ""

        # Detect:
        #
        # return self.ensure_sync(
        #     self.view_functions[rule.endpoint]
        # )(**view_args)

        if isinstance(
            value,
            ast.Call,
        ):

            inner_func = value.func

            if isinstance(
                inner_func,
                ast.Call,
            ):

                inner_name = (
                    self._get_call_name(
                        inner_func
                    )
                )

                if inner_name in {
                    "self.ensure_sync",
                    "ensure_sync",
                }:
                    return (
                        "the matched endpoint's "
                        "view function's result"
                    )

            call_name = (
                self._get_call_name(
                    value
                )
            )

            if call_name:
                return (
                    f"the result of "
                    f"`{call_name}()`"
                )

            return (
                "the result of a function call"
            )

        if isinstance(
            value,
            ast.Name,
        ):
            return (
                f"`{value.id}`"
            )

        if isinstance(
            value,
            ast.Attribute,
        ):
            return (
                f"`{self._get_attribute_name(value)}`"
            )

        if isinstance(
            value,
            ast.Constant,
        ):
            return repr(
                value.value
            )

        return (
            "the computed result"
        )

    # ================================================================
    # AST pattern helpers
    # ================================================================

    def _contains_call(
        self,
        tree,
        names,
    ):
        for node in ast.walk(tree):

            if not isinstance(
                node,
                ast.Call,
            ):
                continue

            call_name = (
                self._get_call_name(
                    node
                )
            )

            if call_name in names:
                return True

        return False

    def _contains_assignment_to(
        self,
        tree,
        name,
    ):
        for node in ast.walk(tree):

            if not isinstance(
                node,
                ast.Assign,
            ):
                continue

            for target in node.targets:

                if isinstance(
                    target,
                    ast.Name,
                ) and target.id == name:
                    return True

        return False

    def _contains_assignment_containing(
        self,
        tree,
        text,
    ):
        for node in ast.walk(tree):

            if not isinstance(
                node,
                ast.Assign,
            ):
                continue

            for target in node.targets:

                expression = (
                    self._expression_text(
                        target
                    )
                )

                if text in expression:
                    return True

        return False

    def _expression_text(
        self,
        node,
    ):
        if node is None:
            return ""

        try:
            return ast.unparse(
                node
            )

        except Exception:
            return ""

    # ================================================================
    # AST helpers
    # ================================================================

    def _has_ast_node(
        self,
        code,
        node_type,
    ):
        if not code:
            return False

        try:
            tree = ast.parse(
                textwrap.dedent(code)
            )

        except SyntaxError:
            return False

        return any(
            isinstance(
                node,
                node_type,
            )
            for node in ast.walk(tree)
        )

    def _get_raised_exception_names(
        self,
        code,
    ):
        names = []

        try:
            tree = ast.parse(
                textwrap.dedent(code)
            )

        except SyntaxError:
            return names

        for node in ast.walk(tree):

            if not isinstance(
                node,
                ast.Raise,
            ):
                continue

            name = (
                self._get_exception_name(
                    node.exc
                )
            )

            if name:
                names.append(
                    name
                )

        return names

    def _get_exception_name(
        self,
        node,
    ):
        if node is None:
            return ""

        if isinstance(
            node,
            ast.Call,
        ):
            node = node.func

        if isinstance(
            node,
            ast.Name,
        ):
            return node.id

        if isinstance(
            node,
            ast.Attribute,
        ):
            return (
                self._get_attribute_name(
                    node
                )
            )

        return ""

    def _get_call_name(
        self,
        node,
    ):
        if not isinstance(
            node,
            ast.Call,
        ):
            return ""

        return (
            self._get_callable_name(
                node.func
            )
        )

    def _get_callable_name(
        self,
        node,
    ):
        if isinstance(
            node,
            ast.Name,
        ):
            return node.id

        if isinstance(
            node,
            ast.Attribute,
        ):
            return (
                self._get_attribute_name(
                    node
                )
            )

        return ""

    def _get_attribute_name(
        self,
        node,
    ):
        parts = []

        current = node

        while isinstance(
            current,
            ast.Attribute,
        ):
            parts.append(
                current.attr
            )

            current = current.value

        if isinstance(
            current,
            ast.Name,
        ):
            parts.append(
                current.id
            )

        parts.reverse()

        return ".".join(
            parts
        )

    # ================================================================
    # Graph relationships
    # ================================================================

    def _normalize_relationship(
        self,
        relationship,
    ):
        if isinstance(
            relationship,
            dict,
        ):
            return (
                relationship.get("type")
                or relationship.get(
                    "relationship"
                )
                or ""
            ).upper()

        if isinstance(
            relationship,
            str,
        ):
            if ":" in relationship:
                return (
                    relationship.split(
                        ":",
                        1,
                    )[0]
                    .strip()
                    .upper()
                )

            return (
                relationship.strip().upper()
            )

        return ""

    def _format_relationship(
        self,
        relationship,
    ):
        if not isinstance(
            relationship,
            dict,
        ):
            return ""

        rel_type = (
            self._normalize_relationship(
                relationship
            )
        )

        source = relationship.get(
            "source",
            "",
        )

        target = relationship.get(
            "target",
            "",
        )

        # Never show malformed relationships.
        if not source or not target:
            return ""

        # DEFINES is normally not useful to the final answer.
        if rel_type == "DEFINES":
            return ""

        if rel_type == "CALLS":
            return (
                f"`{source}` calls `{target}`"
            )

        if rel_type == "INHERITS":
            return (
                f"`{source}` inherits from "
                f"`{target}`"
            )

        if rel_type == "INHERITS_METHOD":
            return (
                f"`{source}` inherits the method "
                f"`{target}`"
            )

        if rel_type == "IMPORTS":
            return (
                f"`{source}` imports `{target}`"
            )

        return (
            f"`{source}` — "
            f"{rel_type} → `{target}`"
        )

    # ================================================================
    # Implementation hierarchy
    # ================================================================

    def _implementation_structure(
        self,
        results,
        primary,
    ):
        """Build a meaningful implementation hierarchy.

        Explicit graph relationships are preferred over simply grouping
        methods with the same name.
        """
        primary_name = primary.get("qualified_name", "")

        if not primary_name:
            return []

        structure = []
        relationships = primary.get("graph_relationships", [])

        # Explicit method inheritance.
        for relationship in relationships:
            if not isinstance(relationship, dict):
                continue

            relationship_type = str(
                relationship.get("type", "")
            ).upper()

            source = relationship.get("source", "")
            target = relationship.get("target", "")

            if (
                relationship_type == "INHERITS_METHOD"
                and source == primary_name
                and target
            ):
                structure.append(
                    f"`{source}` inherits its method implementation "
                    f"from `{target}`."
                )

        # Class inheritance.
        for relationship in relationships:
            if not isinstance(relationship, dict):
                continue

            relationship_type = str(
                relationship.get("type", "")
            ).upper()

            source = relationship.get("source", "")
            target = relationship.get("target", "")

            if (
                relationship_type == "INHERITS"
                and source == primary_name
                and target
            ):
                structure.append(
                    f"`{source}` inherits from `{target}`."
                )

        # Other retrieved implementations of the same method.
        method_name = primary_name.split(".")[-1]
        related = []

        for result in results:
            name = result.get("qualified_name", "")

            if not name or name == primary_name:
                continue

            if name.split(".")[-1] != method_name:
                continue

            related.append(name)

        if related:
            names = [primary_name] + related
            structure.append(
                f"Related implementations of `{method_name}` were "
                f"retrieved: {', '.join(names)}."
            )

        return self._deduplicate(structure)

    # ================================================================
    # Related implementations
    # ================================================================

    def _related_implementations(
        self,
        results,
        primary,
    ):
        """Return related implementations with inherited targets first."""
        primary_name = primary.get("qualified_name", "")

        if not primary_name:
            return []

        related = []
        inheritance_targets = []

        # Explicit method-inheritance targets get priority.
        for relationship in primary.get("graph_relationships", []):
            if not isinstance(relationship, dict):
                continue

            if str(relationship.get("type", "")).upper() != "INHERITS_METHOD":
                continue

            if relationship.get("source") != primary_name:
                continue

            target = relationship.get("target", "")

            if target and target not in inheritance_targets:
                inheritance_targets.append(target)

        for target in inheritance_targets:
            for result in results:
                if result.get("qualified_name") == target:
                    related.append(result)
                    break

        # Then add other implementations of the same method.
        method_name = primary_name.split(".")[-1]

        for result in results:
            name = result.get("qualified_name", "")

            if not name or name == primary_name:
                continue

            if name.split(".")[-1] != method_name:
                continue

            if result not in related:
                related.append(result)

        return related[:5]

    # ================================================================
    # General utilities
    # ================================================================

    def _is_not_implemented(
        self,
        code,
    ):
        return (
            "NotImplementedError"
            in self._get_raised_exception_names(
                code
            )
        )

    def _deduplicate(
        self,
        items,
    ):
        seen = set()
        result = []

        for item in items:

            normalized = item.strip()

            if not normalized:
                continue

            if normalized in seen:
                continue

            seen.add(
                normalized
            )

            result.append(
                normalized
            )

        return result


# ====================================================================
# Standalone test
# ====================================================================

if __name__ == "__main__":

    generator = AnswerGenerator()

    sample_context = {
        "results": [
            {
                "qualified_name":
                    "Example.process",

                "file":
                    "example.py",

                "line":
                    10,

                "code":
                    """
def process(self, value):
    if value is None:
        return None

    result = self.transform(value)
    return result
""",

                "evidence": {
                    "bm25": {
                        "rank": 1
                    },
                    "semantic": {
                        "rank": 2
                    },
                },

                "graph_relationships": [
                    {
                        "source":
                            "Example.process",

                        "target":
                            "Example.transform",

                        "type":
                            "CALLS",
                    }
                ],
            }
        ]
    }

    print(
        generator.generate(
            "How does processing work?",
            sample_context,
        )
    )
