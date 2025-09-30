import re
import random
import string
import subprocess
import os
from typing import List, Set, Tuple, Dict, Optional


class RegexMutator:
    """Generate negative examples through systematic regex mutations"""

    def __init__(self):
        self.mutation_rules = [
            self._mutate_quantifiers,
            self._mutate_anchors,
            self._mutate_character_classes,
            self._mutate_boundaries,
            self._mutate_alternations,
            self._mutate_escapes,
            self._mutate_literals,
        ]

    def generate_negative_examples_via_mutation(self, original_pattern: str, count: int = 10) -> List[str]:
        """
        Generate negative examples by:
        1. Mutating the original pattern
        2. Generating strings that match the mutated pattern
        3. Filtering for strings that DON'T match the original pattern
        """
        negative_examples = set()

        # Apply each mutation rule multiple times
        for mutation_func in self.mutation_rules:
            try:
                mutations = mutation_func(original_pattern)
                for mutated_pattern, mutation_desc in mutations:
                    # Generate positive examples for the mutated pattern
                    mutated_positives = self._generate_simple_positives_for_pattern(mutated_pattern)

                    # Test which ones are rejected by the original pattern
                    for test_string in mutated_positives:
                        if self._test_string_rejection(test_string, original_pattern):
                            negative_examples.add(test_string)
                            if len(negative_examples) >= count:
                                break

                    if len(negative_examples) >= count:
                        break
            except Exception as e:
                # Skip mutations that create invalid patterns
                continue

            if len(negative_examples) >= count:
                break

        return list(negative_examples)[:count]

    def _mutate_quantifiers(self, pattern: str) -> List[Tuple[str, str]]:
        """CRITICAL: Quantifier mutations expose most semantic differences"""
        mutations = []

        # Rule 1: ? → nothing (remove optionality)
        pattern_no_optional = re.sub(r'([^\\])\?', r'\1', pattern)
        pattern_no_optional = re.sub(r'^([^\\])\?', r'\1', pattern_no_optional)
        if pattern_no_optional != pattern:
            mutations.append((pattern_no_optional, "removed_optional_quantifier"))

        # Rule 2: * → + (zero-or-more → one-or-more)
        pattern_star_to_plus = pattern.replace('*', '+')
        if pattern_star_to_plus != pattern:
            mutations.append((pattern_star_to_plus, "star_to_plus"))

        # Rule 3: + → * (one-or-more → zero-or-more)
        pattern_plus_to_star = pattern.replace('+', '*')
        if pattern_plus_to_star != pattern:
            mutations.append((pattern_plus_to_star, "plus_to_star"))

        # Rule 4: {n,m} quantifier mutations
        def replace_quantifier(match):
            full = match.group(0)
            n, m = match.groups()
            n, m = int(n), int(m) if m else None
            alternatives = []

            if n > 0:
                alternatives.append(f"{{{n - 1},{m if m else n}}}")
            if m is None:
                alternatives.append(f"{{{n + 1}}}")
            elif m > n:
                alternatives.append(f"{{{n},{m - 1}}}")
                alternatives.append(f"{{{n + 1},{m}}}")

            return random.choice(alternatives) if alternatives else full

        quantifier_pattern = r'\{(\d+)(?:,(\d+))?\}'
        if re.search(quantifier_pattern, pattern):
            for _ in range(3):
                mutated = re.sub(quantifier_pattern, replace_quantifier, pattern)
                if mutated != pattern:
                    mutations.append((mutated, "quantifier_range_mutation"))

        # Rule 5: Exact count to range
        exact_pattern = r'\{(\d+)\}'
        for match in re.finditer(exact_pattern, pattern):
            n = int(match.group(1))
            if n > 0:
                mutations.append((pattern.replace(match.group(0), f"{{{n - 1},{n + 1}}}"), "exact_to_range"))
                mutations.append((pattern.replace(match.group(0), f"{{{n},{n + 1}}}"), "exact_to_range_up"))
                if n > 1:
                    mutations.append((pattern.replace(match.group(0), f"{{{n - 1},{n}}}"), "exact_to_range_down"))

        return mutations

    def _mutate_anchors(self, pattern: str) -> List[Tuple[str, str]]:
        """CRITICAL: Anchor mutations expose boundary differences"""
        mutations = []

        if pattern.startswith('^'):
            mutations.append((pattern[1:], "removed_start_anchor"))

        if pattern.endswith('$'):
            mutations.append((pattern[:-1], "removed_end_anchor"))

        if not pattern.startswith('^'):
            mutations.append(('^' + pattern, "added_start_anchor"))

        if not pattern.endswith('$'):
            mutations.append((pattern + '$', "added_end_anchor"))

        if pattern.startswith('^') and pattern.endswith('$'):
            mutations.append((pattern[1:-1], "removed_both_anchors"))

        return mutations

    def _mutate_character_classes(self, pattern: str) -> List[Tuple[str, str]]:
        """Character class mutations to expose class boundary differences"""
        mutations = []

        if '\\d' in pattern:
            mutations.append((pattern.replace('\\d', '\\w'), "digits_to_word_chars"))
            mutations.append((pattern.replace('\\d', '[0-9]'), "d_to_bracket_digits"))

        if '\\w' in pattern:
            mutations.append((pattern.replace('\\w', '\\d'), "word_chars_to_digits"))
            mutations.append((pattern.replace('\\w', '[a-zA-Z0-9_]'), "w_to_explicit_class"))

        if '[a-zA-Z]' in pattern:
            mutations.append((pattern.replace('[a-zA-Z]', '[a-z]'), "both_case_to_lower"))
            mutations.append((pattern.replace('[a-zA-Z]', '[A-Z]'), "both_case_to_upper"))

        if '[0-9]' in pattern:
            mutations.append((pattern.replace('[0-9]', '[1-9]'), "include_zero_to_exclude"))
            mutations.append((pattern.replace('[0-9]', '\\d'), "bracket_digits_to_d"))

        if '[1-9]' in pattern:
            mutations.append((pattern.replace('[1-9]', '[0-9]'), "exclude_zero_to_include"))

        return mutations

    def _mutate_boundaries(self, pattern: str) -> List[Tuple[str, str]]:
        """CRITICAL: Word boundary mutations expose anchoring differences"""
        mutations = []

        if '\\b' in pattern:
            mutations.append((pattern.replace('\\b', ''), "removed_word_boundaries"))

        if '\\d' in pattern and '\\b' not in pattern:
            mutated = re.sub(r'\\d(\{[^}]+\})?', r'\\b\\d\1\\b', pattern)
            if mutated != pattern:
                mutations.append((mutated, "added_word_boundaries_to_digits"))

        if '\\b' in pattern:
            leading_replaced = re.sub(r'^\\b', '^', pattern)
            if leading_replaced != pattern:
                mutations.append((leading_replaced, "word_boundary_to_start_anchor"))

            trailing_replaced = re.sub(r'\\b$', '$', pattern)
            if trailing_replaced != pattern:
                mutations.append((trailing_replaced, "word_boundary_to_end_anchor"))

        return mutations

    def _mutate_alternations(self, pattern: str) -> List[Tuple[str, str]]:
        """Alternation mutations to expose choice differences"""
        mutations = []

        alternation_pattern = r'\(([^|)]+)\|([^|)]+)\)'
        for match in re.finditer(alternation_pattern, pattern):
            option1, option2 = match.groups()
            mutations.append((pattern.replace(match.group(0), option1), f"alternation_to_first_option"))
            mutations.append((pattern.replace(match.group(0), option2), f"alternation_to_second_option"))

        if '[+-]' in pattern:
            mutations.append((pattern.replace('[+-]', '+'), "plus_minus_to_plus"))
            mutations.append((pattern.replace('[+-]', '-'), "plus_minus_to_minus"))

        return mutations

    def _mutate_escapes(self, pattern: str) -> List[Tuple[str, str]]:
        """Escape mutations to expose literal vs special character differences"""
        mutations = []

        escape_chars = ['.', '+', '*', '?', '^', '$', '(', ')', '[', ']', '{', '}', '|', '\\']
        for char in escape_chars:
            escaped = '\\' + char
            if escaped in pattern:
                mutations.append((pattern.replace(escaped, char), f"removed_escape_from_{char}"))

        return mutations

    def _mutate_literals(self, pattern: str) -> List[Tuple[str, str]]:
        """Literal character mutations"""
        mutations = []

        literal_chars = []
        i = 0
        in_brackets = False
        while i < len(pattern):
            if pattern[i] == '[':
                in_brackets = True
            elif pattern[i] == ']':
                in_brackets = False
            elif pattern[i] == '\\':
                i += 1
            elif not in_brackets and pattern[i].isalnum():
                literal_chars.append((i, pattern[i]))
            i += 1

        for pos, char in literal_chars[:2]:
            if char.isdigit():
                new_digit = str((int(char) + 1) % 10)
                mutated = pattern[:pos] + new_digit + pattern[pos + 1:]
                mutations.append((mutated, f"changed_digit_{char}_to_{new_digit}"))
            elif char.isalpha():
                if char.islower():
                    mutated = pattern[:pos] + char.upper() + pattern[pos + 1:]
                    mutations.append((mutated, f"changed_case_{char}_to_{char.upper()}"))
                else:
                    mutated = pattern[:pos] + char.lower() + pattern[pos + 1:]
                    mutations.append((mutated, f"changed_case_{char}_to_{char.lower()}"))

        return mutations

    def _generate_simple_positives_for_pattern(self, pattern: str, count: int = 5) -> List[str]:
        """Generate simple positive examples for a given pattern"""
        positives = []

        try:
            gen_pattern = pattern
            if gen_pattern.startswith('^'):
                gen_pattern = gen_pattern[1:]
            if gen_pattern.endswith('$'):
                gen_pattern = gen_pattern[:-1]

            if '\\d' in gen_pattern:
                if '{' in gen_pattern:
                    match = re.search(r'\\d\{(\d+)(?:,(\d+))?\}', gen_pattern)
                    if match:
                        min_count = int(match.group(1))
                        max_count = int(match.group(2)) if match.group(2) else min_count
                        for length in range(min_count, min(max_count + 1, min_count + 3)):
                            positives.append('1' * length)
                            positives.append('0' * length)
                elif '+' in gen_pattern:
                    positives.extend(['1', '123', '0', '456'])
                elif '*' in gen_pattern:
                    positives.extend(['', '1', '123'])
                else:
                    positives.extend(['1', '5', '0'])

            if '[a-zA-Z]' in gen_pattern:
                positives.extend(['a', 'Z', 'test', 'ABC'])

            if '\\w' in gen_pattern:
                positives.extend(['a', '1', '_', 'test123'])

            if '-' in gen_pattern and '\\d' in gen_pattern:
                positives.extend(['12345-6789', '123-45-6789'])

            if not positives:
                positives.extend(['test', '123', 'a', ''])

        except Exception:
            positives = ['test', '123', 'a', '']

        return positives[:count]

    def _test_string_rejection(self, test_string: str, original_pattern: str) -> bool:
        """Test if a string is rejected by the original pattern"""
        try:
            return not bool(re.fullmatch(original_pattern, test_string))
        except Exception:
            return False


class RegexNegativeGenerator:
    """Generate negative test strings for a given regex pattern with improved discriminative capabilities"""

    def __init__(self, mutrex_jar_path="./mutrex/mutrex.jar"):
        self.common_chars = string.ascii_letters + string.digits
        self.special_chars = "!@#$%^&*()_+-=[]{}|;:,.<>?/~`"
        self.whitespace_chars = " \t\n\r"
        self.mutrex_jar_path = os.path.abspath(mutrex_jar_path)
        self.mutator = RegexMutator()

    def is_mutrex_available(self):
        """Check if MutRex JAR is available"""
        return os.path.exists(self.mutrex_jar_path)

    def generate_enhanced_positive_examples(self, regex_pattern: str, count: int = 8) -> List[str]:
        """
        Generate positive examples using multiple strategies:
        1. MutRex JAR (if available)
        2. Pattern analysis with boundary testing
        3. Quantifier edge cases
        """
        positives = set()

        # Strategy 1: Try MutRex JAR for positive examples
        if self.is_mutrex_available():
            try:
                mutrex_positives = self._generate_positives_with_mutrex_jar(regex_pattern, count // 2)
                positives.update(mutrex_positives)
            except Exception as e:
                print(f"MutRex positive generation failed: {e}")

        # Strategy 2: Enhanced pattern-based generation with boundary testing
        pattern_positives = self._generate_enhanced_positives_by_analysis(regex_pattern, count)
        positives.update(pattern_positives)

        return list(positives)[:count]

    def generate_enhanced_negative_examples(self, regex_pattern: str, count: int = 8) -> List[str]:
        """
        Generate negative examples using multiple strategies:
        1. Regex mutation approach (primary)
        2. MutRex JAR (if available)
        3. Built-in generator (fallback)
        """
        negatives = set()

        # Strategy 1: Mutation-based negatives (MOST IMPORTANT)
        try:
            mutation_negatives = self.mutator.generate_negative_examples_via_mutation(regex_pattern, count // 2)
            negatives.update(mutation_negatives)
            print(f"Generated {len(mutation_negatives)} mutation-based negatives")
        except Exception as e:
            print(f"Mutation-based negative generation failed: {e}")

        # Strategy 2: MutRex JAR negatives
        if self.is_mutrex_available():
            try:
                mutrex_negatives = self._generate_negatives_with_mutrex_jar(regex_pattern, count // 2)
                negatives.update(mutrex_negatives)
            except Exception as e:
                print(f"MutRex negative generation failed: {e}")

        # Strategy 3: Built-in generator (fallback)
        if len(negatives) < count // 2:
            try:
                builtin_negatives = self.generate_negative_strings(regex_pattern, count // 2)
                negatives.update(builtin_negatives)
            except Exception as e:
                print(f"Built-in negative generation failed: {e}")

        return list(negatives)[:count]

    def _generate_enhanced_positives_by_analysis(self, regex_pattern, count=8):
        """Generate positives with focus on boundary and edge cases"""
        positives = set()

        # Remove anchors for analysis
        analysis_pattern = regex_pattern
        is_anchored_start = analysis_pattern.startswith('^')
        is_anchored_end = analysis_pattern.endswith('$')

        if is_anchored_start:
            analysis_pattern = analysis_pattern[1:]
        if is_anchored_end:
            analysis_pattern = analysis_pattern[:-1]

        # Base examples based on pattern content
        base_examples = self._generate_base_examples_by_pattern(analysis_pattern)
        positives.update(base_examples)

        # Quantifier edge cases
        quantifier_examples = self._generate_quantifier_edge_cases(analysis_pattern)
        positives.update(quantifier_examples)

        # Boundary testing examples - CRITICAL for exposing anchoring differences
        if not is_anchored_start or not is_anchored_end:
            boundary_examples = self._generate_boundary_test_cases(base_examples, is_anchored_start, is_anchored_end)
            positives.update(boundary_examples)

        return list(positives)[:count]

    def _generate_base_examples_by_pattern(self, pattern):
        """Generate base positive examples based on pattern analysis"""
        examples = set()

        # Digit patterns
        if re.search(r'\\d\{(\d+)\}', pattern):
            match = re.search(r'\\d\{(\d+)\}', pattern)
            count = int(match.group(1))
            examples.update([
                '1' * count,
                '0' * count,
                '9' * count,
                '123456789'[:count] if count <= 9 else ('123456789' * ((count // 9) + 1))[:count]
            ])
        elif re.search(r'\\d\{(\d+),(\d+)\}', pattern):
            match = re.search(r'\\d\{(\d+),(\d+)\}', pattern)
            min_count, max_count = int(match.group(1)), int(match.group(2))
            for length in [min_count, max_count, (min_count + max_count) // 2]:
                if length > 0:
                    examples.update([
                        '1' * length,
                        '0' * length,
                        '9' * length
                    ])
        elif '\\d+' in pattern:
            examples.update(['1', '123', '0', '999'])
        elif '\\d*' in pattern:
            examples.update(['', '1', '123'])
        elif '\\d' in pattern:
            examples.update(['1', '5', '0', '9'])

        # Letter patterns
        if '[a-zA-Z]+' in pattern:
            examples.update(['a', 'test', 'ABC', 'Test'])
        elif '[a-zA-Z]*' in pattern:
            examples.update(['', 'a', 'test'])
        elif '[a-zA-Z]' in pattern:
            examples.update(['a', 'Z', 'M'])
        elif '[a-z]' in pattern:
            examples.update(['a', 'test', 'xyz'])
        elif '[A-Z]' in pattern:
            examples.update(['A', 'TEST', 'XYZ'])

        # Alphanumeric patterns
        if '[a-zA-Z0-9]' in pattern or '\\w' in pattern:
            examples.update(['a', '1', 'test123', 'ABC_123'])
            if '\\w' in pattern:
                examples.add('test_123')

        # Specific format patterns
        if '-' in pattern:
            if '\\d' in pattern:
                if re.search(r'\\d\{3\}-\\d\{2\}-\\d\{4\}', pattern):
                    examples.update(['123-45-6789', '000-00-0000', '999-99-9999'])
                elif re.search(r'\\d\{5\}-\\d\{4\}', pattern):
                    examples.update(['12345-6789', '00000-0000', '99999-9999'])

        # Sign patterns for signed integers
        if '[+-]' in pattern or '[-+]' in pattern:
            if '\\d' in pattern:
                examples.update(['+123', '-456', '+0', '-0'])

        return examples

    def _generate_quantifier_edge_cases(self, pattern):
        """Generate examples that test quantifier boundaries"""
        examples = set()

        # Test minimum and maximum bounds for ranges
        range_matches = re.findall(r'\\d\{(\d+),(\d+)\}', pattern)
        for min_str, max_str in range_matches:
            min_val, max_val = int(min_str), int(max_str)
            examples.add('1' * min_val)
            examples.add('1' * max_val)
            if min_val > 0:
                examples.add('1' * (min_val - 1))
            if max_val < 20:
                examples.add('1' * (max_val + 1))

        if '+' in pattern:
            examples.add('')
        if '*' in pattern:
            examples.add('')

        if '?' in pattern:
            optional_matches = re.findall(r'([^\\])\?', pattern)
            for char in optional_matches:
                examples.add(char)
                examples.add('')

        return examples

    def _generate_boundary_test_cases(self, base_examples, is_anchored_start, is_anchored_end):
        """CRITICAL: Generate boundary test cases to expose anchoring differences"""
        boundary_examples = set()

        for base in list(base_examples)[:3]:
            if not base:
                continue

            if not is_anchored_start:
                boundary_examples.update([
                    f'prefix{base}',
                    f' {base}',
                    f'x{base}',
                    f'_{base}',
                    f'123{base}',
                ])

            if not is_anchored_end:
                boundary_examples.update([
                    f'{base}suffix',
                    f'{base} ',
                    f'{base}x',
                    f'{base}_',
                    f'{base}123',
                ])

            if not is_anchored_start and not is_anchored_end:
                boundary_examples.update([
                    f'pre{base}suf',
                    f' {base} ',
                    f'x{base}x',
                    f'_{base}_',
                ])

        return boundary_examples

    def _generate_positives_with_mutrex_jar(self, regex_pattern, count):
        """Generate positive examples using MutRex JAR"""
        try:
            mutrex_pattern = self._strip_anchors_for_mutrex(regex_pattern)
            escaped_pattern = mutrex_pattern.replace('"', '\\"')

            cmd = ["java", "-jar", self.mutrex_jar_path, escaped_pattern]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

            if result.returncode == 0:
                positive_examples = self._parse_mutrex_output_for_positives(result.stdout)
                return [s for s in positive_examples if self._is_valid_string(s)][:count]
            else:
                return []
        except Exception:
            return []

    def _generate_negatives_with_mutrex_jar(self, regex_pattern, count):
        """Generate negative examples using MutRex JAR"""
        try:
            mutrex_pattern = self._strip_anchors_for_mutrex(regex_pattern)
            escaped_pattern = mutrex_pattern.replace('"', '\\"')

            cmd = ["java", "-jar", self.mutrex_jar_path, escaped_pattern]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

            if result.returncode == 0:
                negative_examples = self._parse_mutrex_output_for_negatives(result.stdout)
                return [s for s in negative_examples if self._is_valid_string(s)][:count]
            else:
                return []
        except Exception:
            return []

    def _parse_mutrex_output_for_positives(self, output):
        """Parse MutRex output to extract positive examples (ACCEPT strings)"""
        positive_examples = []
        lines = output.strip().split('\n')

        for line in lines:
            line = line.strip()
            if not line or line.startswith("tests for regular expression"):
                continue

            match = re.match(r'"([^"]*)" \(ACCEPT\)', line)
            if match:
                test_string = match.group(1)
                positive_examples.append(test_string)

        return positive_examples

    def _parse_mutrex_output_for_negatives(self, output):
        """Parse MutRex output to extract negative examples (REJECT strings)"""
        negative_examples = []
        lines = output.strip().split('\n')

        for line in lines:
            line = line.strip()
            if not line or line.startswith("tests for regular expression"):
                continue

            match = re.match(r'"([^"]*)" \(REJECT\)', line)
            if match:
                test_string = match.group(1)
                negative_examples.append(test_string)

        return negative_examples

    def _strip_anchors_for_mutrex(self, pattern):
        """Remove start ^ and end $ anchors for MutRex compatibility"""
        if pattern.startswith('^'):
            pattern = pattern[1:]
        if pattern.endswith('$'):
            pattern = pattern[:-1]
        if not pattern:
            pattern = ".*"
        return pattern

    def _is_valid_string(self, s):
        """Check if string meets our criteria"""
        return (len(s) < 35 and
                all(32 <= ord(c) <= 126 for c in s) and
                s != "" or s == "")

    def enhanced_bidirectional_verification(self, final_candidate, ground_truth_pattern, pos_count=8, neg_count=8):
        """
        Enhanced verification with mutation-based negatives and improved positives
        Now includes discriminative test cases that were previously missing
        """

        print(f"\nENHANCED BIDIRECTIONAL VERIFICATION v3.0 (WITH MUTATIONS)")
        print(f"Final candidate: {final_candidate}")
        print(f"Ground truth: {ground_truth_pattern}")

        # Generate enhanced positive examples
        print(f"\n1. Generating REALISTIC POSITIVE examples...")
        positive_examples = self.generate_enhanced_positive_examples(final_candidate, count=pos_count)
        print(f"Generated {len(positive_examples)} realistic positives:")
        for i, example in enumerate(positive_examples, 1):
            print(f"   {i}. '{example}'")

        # Generate discriminative test cases
        print(f"\n2. Generating DISCRIMINATIVE NEGATIVE examples...")
        discriminative_tests = self.generate_discriminative_negatives(final_candidate, count=4)
        discriminative_test_cases = []
        for i, test_string in enumerate(discriminative_tests, 1):
            test_case = {
                'string': test_string,
                'type': f'discriminative_test_{i}',
                'expected_difference': True,
                'reason': 'Generated to expose pattern differences'
            }
            discriminative_test_cases.append(test_case)

        print(f"Generated {len(discriminative_test_cases)} discriminative test cases:")
        for i, test_case in enumerate(discriminative_test_cases, 1):
            print(f"   {i}. '{test_case['string']}' ({test_case['type']})")

        # Generate enhanced negative examples
        print(f"\nGenerating enhanced negative examples...")
        negative_examples = self.generate_enhanced_negative_examples(final_candidate, count=neg_count)
        print(f"Generated {len(negative_examples)} negative examples:")
        for i, example in enumerate(negative_examples, 1):
            print(f"   {i}. '{example}'")

        # Step 1: Test positive examples (MOST IMPORTANT - was missing before!)
        print(f"\n2. Testing POSITIVE examples:")
        positive_disagreements_pos = 0
        critical_disagreements_pos = 0

        for i, pos_example in enumerate(positive_examples, 1):
            ground_truth_matches = self._test_string_against_regex(pos_example, ground_truth_pattern)
            candidate_matches = self._test_string_against_regex(pos_example, final_candidate)

            print(f"   Positive {i}: '{pos_example}'")
            print(f"      Candidate: {'ACCEPTS' if candidate_matches else 'REJECTS'}")
            print(f"      Ground truth: {'ACCEPTS' if ground_truth_matches else 'REJECTS'}")

            if ground_truth_matches != candidate_matches:
                positive_disagreements_pos += 1

                # Positive disagreements are often critical because:
                # - Positive examples are generated FOR the candidate pattern
                # - If GT disagrees, there's likely a semantic difference
                critical_disagreements_pos += 1
                print(f"      ❌ CRITICAL DISAGREEMENT: Positive example shows semantic difference")
            else:
                print(f"      ✓ Agreement")

        # Step 2: Test discriminative cases
        print(f"\n3. Testing DISCRIMINATIVE examples:")
        discriminative_disagreements = 0
        critical_disagreements_disc = 0

        for i, test_case in enumerate(discriminative_test_cases, 1):
            test_string = test_case['string']
            test_type = test_case['type']
            expected_difference = test_case.get('expected_difference', False)

            ground_truth_matches = self._test_string_against_regex(test_string, ground_truth_pattern)
            candidate_matches = self._test_string_against_regex(test_string, final_candidate)

            print(f"   Test {i}: '{test_string}' ({test_type})")
            print(f"      Candidate: {'ACCEPTS' if candidate_matches else 'REJECTS'}")
            print(f"      Ground truth: {'ACCEPTS' if ground_truth_matches else 'REJECTS'}")

            disagreement = (ground_truth_matches != candidate_matches)

            if disagreement:
                discriminative_disagreements += 1

                # Determine if this is a critical disagreement
                is_critical = (
                        expected_difference or  # We expected this to show a difference
                        test_type in ['anchoring_discriminative', 'format_flexibility', 'anchoring',
                                      'optional_component', 'character_restriction'] or
                        'boundary' in test_type.lower()
                )

                if is_critical:
                    critical_disagreements_disc += 1
                    print(f"      ❌ CRITICAL DISAGREEMENT: {test_case.get('reason', 'Pattern semantic difference')}")
                else:
                    print(f"      ❌ DISAGREEMENT")
            else:
                print(f"      ✓ Agreement")

        # Step 3: Test negative examples
        print(f"\n4. Testing NEGATIVE examples:")
        negative_disagreements = 0

        for i, neg_example in enumerate(negative_examples, 1):
            ground_truth_matches = self._test_string_against_regex(neg_example, ground_truth_pattern)
            candidate_matches = self._test_string_against_regex(neg_example, final_candidate)

            print(f"   Negative {i}: '{neg_example}'")
            print(f"      Candidate: {'ACCEPTS' if candidate_matches else 'REJECTS'}")
            print(f"      Ground truth: {'ACCEPTS' if ground_truth_matches else 'REJECTS'}")

            if ground_truth_matches != candidate_matches:
                negative_disagreements += 1
                print(f"      ❌ DISAGREEMENT")
            else:
                print(f"      ✓ Agreement")

        # Step 4: Calculate verdict with ALL disagreements
        total_examples = len(positive_examples) + len(discriminative_test_cases) + len(negative_examples)
        total_disagreements = positive_disagreements_pos + discriminative_disagreements + negative_disagreements
        critical_disagreements = critical_disagreements_pos + critical_disagreements_disc
        disagreement_rate = total_disagreements / total_examples if total_examples > 0 else 0
        critical_rate = critical_disagreements / (len(positive_examples) + len(discriminative_test_cases)) if (
                                                                                                                          len(positive_examples) + len(
                                                                                                                      discriminative_test_cases)) > 0 else 0

        print(f"\n5. COMPARATIVE VERIFICATION VERDICT:")
        print(f"   Total examples: {total_examples}")
        print(f"   Positive disagreements: {positive_disagreements_pos}")
        print(f"   Discriminative disagreements: {discriminative_disagreements}")
        print(f"   Negative disagreements: {negative_disagreements}")
        print(f"   Critical disagreements: {critical_disagreements}")
        print(f"   Overall disagreement rate: {disagreement_rate:.2f}")
        print(f"   Critical disagreement rate: {critical_rate:.2f}")
        print(f"   Using ZERO TOLERANCE thresholds: any disagreement = rejection")
        print(f"   Adjusted thresholds: general={disagreement_rate:.2f}, critical={critical_rate:.2f}")

        verification_method = "Enhanced (Mutations + MutRex)" if self.is_mutrex_available() else "Enhanced (Mutations + Built-in)"

        # STRICT ZERO-TOLERANCE THRESHOLDS
        general_threshold = 0.00  # Zero tolerance
        critical_threshold = 0.00  # Zero tolerance

        if critical_disagreements > 0:
            reason = f"Critical disagreements found: {critical_disagreements} critical issues detected ({verification_method})"
            print(f"   RESULT: REJECTED - {reason}")
            return False, reason, True
        elif total_disagreements > 0:
            reason = f"Disagreements found: {total_disagreements} total disagreements detected ({verification_method})"
            print(f"   RESULT: REJECTED - {reason}")
            return False, reason, True
        else:
            reason = f"PERFECT MATCH: No disagreements found on {total_examples} test cases"
            print(f"   RESULT: VERIFIED - {reason}")
            return True, reason, True
    def _test_string_against_regex(self, test_string, regex_pattern):
        """Test if a string matches a regex pattern using FULL-STRING matching"""
        try:
            return bool(re.fullmatch(regex_pattern, test_string))
        except Exception as e:
            return False

    # Keep all existing methods from the original file...
    def generate_negative_strings(self, regex_pattern: str, count: int = 10) -> List[str]:
        """
        Generate negative test strings for the given regex pattern

        Args:
            regex_pattern: The regex pattern to generate negatives for
            count: Number of negative strings to generate

        Returns:
            List of strings that should NOT match the regex
        """
        try:
            # Compile the regex to validate it
            compiled_regex = re.compile(regex_pattern)
        except re.error as e:
            raise ValueError(f"Invalid regex pattern: {e}")

        negative_strings = set()

        # Strategy 1: Analyze pattern structure and violate constraints
        structural_negatives = self._generate_structural_violations(regex_pattern)
        negative_strings.update(structural_negatives)

        # Strategy 2: Generate common violation patterns
        common_negatives = self._generate_common_violations(regex_pattern)
        negative_strings.update(common_negatives)

        # Strategy 3: Length-based violations
        length_negatives = self._generate_length_violations(regex_pattern)
        negative_strings.update(length_negatives)

        # Strategy 4: Character class violations
        char_negatives = self._generate_character_violations(regex_pattern)
        negative_strings.update(char_negatives)

        # Strategy 5: Boundary violations
        boundary_negatives = self._generate_boundary_violations(regex_pattern)
        negative_strings.update(boundary_negatives)

        # Filter out strings that actually match (safety check)
        filtered_negatives = []
        for test_string in negative_strings:
            try:
                if not compiled_regex.fullmatch(test_string):
                    filtered_negatives.append(test_string)
            except:
                # If testing fails, include it anyway
                filtered_negatives.append(test_string)

        # Return up to the requested count
        return list(filtered_negatives)[:count]

    def generate_discriminative_negatives(self, candidate_pattern: str, description: str = "", count: int = 10) -> List[
        str]:
        """
        Generate discriminative negative examples to detect over-permissive patterns

        Args:
            candidate_pattern: The regex pattern to test
            description: Natural language description for context
            count: Number of negative strings to generate

        Returns:
            List of test strings that expose systematic over-permissiveness
        """
        negatives = set()

        # Strategy 1: Anchoring discrimination
        anchoring_negatives = self._generate_anchoring_tests(candidate_pattern, description)
        negatives.update(anchoring_negatives)

        # Strategy 2: Quantifier precision tests
        quantifier_negatives = self._generate_quantifier_tests(candidate_pattern, description)
        negatives.update(quantifier_negatives)

        # Strategy 3: Character class boundary tests
        char_class_negatives = self._generate_character_class_tests(candidate_pattern, description)
        negatives.update(char_class_negatives)

        # Strategy 4: Format structure tests
        structure_negatives = self._generate_structure_tests(candidate_pattern, description)
        negatives.update(structure_negatives)

        # Strategy 5: Context sensitivity tests
        context_negatives = self._generate_context_tests(candidate_pattern, description)
        negatives.update(context_negatives)

        return list(negatives)[:count]

    def verify_with_discriminative_negatives(self, candidate_pattern: str, description: str = "") -> Tuple[
        bool, str, List[Dict]]:
        """
        Main verification method using discriminative negatives
        Returns (is_acceptable, reason, test_details)
        """
        try:
            compiled_candidate = re.compile(candidate_pattern)
        except re.error:
            return False, "Invalid regex pattern", []

        # Generate discriminative test cases
        test_cases = self.generate_discriminative_negatives(candidate_pattern, description, count=15)

        violations = []
        violation_details = []

        for test_case in test_cases:
            try:
                candidate_matches = bool(compiled_candidate.fullmatch(test_case))

                # Check if this test case reveals a problem
                violation_reason = self._analyze_violation(test_case, candidate_matches, candidate_pattern, description)

                if violation_reason:
                    violations.append(test_case)
                    violation_details.append({
                        'test_case': test_case,
                        'candidate_matches': candidate_matches,
                        'violation_reason': violation_reason
                    })

            except Exception as e:
                # If testing fails, that's also suspicious
                violations.append(test_case)
                violation_details.append({
                    'test_case': test_case,
                    'candidate_matches': None,
                    'violation_reason': f'Testing error: {e}'
                })

        # Calculate violation rate
        violation_rate = len(violations) / len(test_cases) if test_cases else 0

        # Decision threshold - tune this based on experiments
        threshold = 0.2  # More aggressive threshold

        if violation_rate > threshold:
            reason = f"High violation rate: {violation_rate:.2f} ({len(violations)}/{len(test_cases)} violations)"
            return False, reason, violation_details[:3]  # Show first 3 violations
        else:
            reason = f"Acceptable violation rate: {violation_rate:.2f}"
            return True, reason, violation_details[:2]  # Show first 2 for transparency

    def _generate_anchoring_tests(self, pattern: str, description: str) -> Set[str]:
        """Test if pattern is too loose about boundaries - GENERATE DISAGREEMENT CASES"""
        tests = set()

        # Critical: Generate cases where word boundaries vs anchors disagree
        if '\\b' in pattern and any(word in description.lower() for word in ['exactly', 'only', 'just', 'matches']):
            # For digit patterns, generate valid digits in larger contexts
            if '\\d' in pattern:
                # Extract the digit count
                digit_counts = re.findall(r'\\d\{(\d+)\}', pattern)
                if digit_counts:
                    count = int(digit_counts[0])
                    valid_digits = '1' * count
                    # These should be rejected by anchored patterns but accepted by word boundary patterns
                    tests.add(f'abc{valid_digits}')  # prefix
                    tests.add(f'{valid_digits}def')  # suffix
                    tests.add(f'abc{valid_digits}def')  # both
                    tests.add(f' {valid_digits} ')  # spaces
                    tests.add(f'_{valid_digits}_')  # underscores
                else:
                    # Fallback for simpler digit patterns
                    tests.update(['abc12345', '12345def', 'abc12345def', ' 12345 '])

            # For letter patterns
            if '[a-zA-Z]' in pattern:
                tests.update(['123abc', 'abc123', '123abc456', ' abc '])

        # Also test unanchored patterns that might be too permissive
        if not pattern.startswith('^') and not pattern.endswith('$'):
            if any(word in description.lower() for word in ['exactly', 'format', 'structured']):
                tests.update(['prefix123', '123suffix', 'prefix123suffix'])

        return tests

    def _generate_quantifier_tests(self, pattern: str, description: str) -> Set[str]:
        """Test quantifier precision - exactly vs at least vs at most"""
        tests = set()

        # Extract digit quantifiers
        digit_quantifiers = re.findall(r'\\d\{(\d+)\}', pattern)
        for qty_str in digit_quantifiers:
            qty = int(qty_str)

            # Test boundaries around exact quantities
            if 'exactly' in description.lower():
                # Should reject more/fewer than exact amount
                tests.add('1' * (qty - 1))  # Too few
                tests.add('1' * (qty + 1))  # Too many

            # Test with mixed content
            if qty >= 3:
                tests.add('1' * (qty - 1) + 'a')  # Wrong character at end
                tests.add('a' + '1' * (qty - 1))  # Wrong character at start

        # Test plus vs star vs exact quantifiers
        if '+' in pattern and 'one or more' not in description.lower():
            tests.add('')  # Empty might be wrong for +

        if '*' in pattern and 'zero or more' not in description.lower():
            tests.add('')  # Empty might be wrong interpretation

        return tests

    def _generate_character_class_tests(self, pattern: str, description: str) -> Set[str]:
        """Test character class boundaries"""
        tests = set()

        # Digit vs letter confusion
        if '\\d' in pattern or '[0-9]' in pattern:
            tests.update(['abc', 'a1b', '1a2b'])

        if '[a-zA-Z]' in pattern:
            tests.update(['123', '1a2', 'a1b2'])

        # Word characters vs specific classes
        if '\\w' in pattern:
            # Test if description implies more restrictive than \w
            if 'alphanumeric' in description.lower():
                tests.update(['test_', 'test-', 'test@'])  # \w allows _ but maybe user doesn't want it

        # Unicode vs ASCII
        if any(char_class in pattern for char_class in ['[a-z]', '[A-Z]', '[a-zA-Z]']):
            tests.update(['cafÃ©', 'naÃ¯ve', 'rÃ©sumÃ©'])  # Non-ASCII letters

        return tests

    def _generate_structure_tests(self, pattern: str, description: str) -> Set[str]:
        """Test structural format requirements"""
        tests = set()

        # Hyphen-separated formats
        if '-' in pattern:
            # Test without hyphens
            clean_pattern = pattern.replace('-', '')
            if '\\d' in clean_pattern:
                tests.add('123456789')  # No hyphens
                tests.add('123-456789')  # Wrong hyphen placement
                tests.add('123--456')  # Double hyphens

        # Multiple format requirements (like ZIP or ZIP+4)
        if '|' in description or 'or' in description.lower():
            # Current pattern might miss the OR cases
            if 'zip' in description.lower():
                tests.update(['12345-6789', '12345'])  # Both formats

        return tests

    def _generate_context_tests(self, pattern: str, description: str) -> Set[str]:
        """Test context sensitivity based on description"""
        tests = set()

        # Social Security Number context
        if 'ssn' in description.lower() or 'social security' in description.lower():
            tests.update([
                '000-00-0000',  # Invalid SSN (all zeros)
                '123-45-67890',  # Too many digits in last part
                '1234-56-789',  # Wrong grouping
            ])

        # ZIP code context
        if 'zip' in description.lower():
            tests.update([
                '1234',  # Too few digits
                '123456',  # Too many digits (if expecting 5)
                '12345-123',  # Wrong ZIP+4 format
            ])

        # Email context (if patterns suggest email-like)
        if '@' in pattern:
            tests.update([
                'test@',  # Incomplete
                '@domain.com',  # Missing local part
                'test.domain',  # Missing @
            ])

        return tests

    def _analyze_violation(self, test_case: str, candidate_matches: bool, pattern: str, description: str) -> Optional[
        str]:
        """Determine if a test case indicates a violation of user intent - FOCUS ON DISAGREEMENT DETECTION"""

        # CRITICAL: Word boundary vs anchoring detection (main source of failures)
        if '\\b' in pattern and candidate_matches:
            # Word boundaries are often wrong when description implies exact matching
            if any(word in description.lower() for word in ['exactly', 'matches', 'only']):
                # Check if this is a valid pattern embedded in larger context
                digit_counts = re.findall(r'\\d\{(\d+)\}', pattern)
                if digit_counts:
                    expected_digits = int(digit_counts[0])
                    # Look for exactly the right number of consecutive digits
                    digit_sequences = re.findall(r'\d+', test_case)
                    if any(len(seq) == expected_digits for seq in digit_sequences):
                        # Pattern matches valid content in larger context - likely over-permissive
                        if len(test_case) > expected_digits:
                            return f"Word boundary pattern accepts valid content in larger context - may be over-permissive for 'exactly' requirement"

        # CRITICAL: Empty string violations (major source of over-permissiveness)
        if candidate_matches and test_case == '':
            if '+' in pattern or any(word in description.lower() for word in ['exactly', 'digit', 'letter']):
                return "Pattern incorrectly accepts empty string"

        # CRITICAL: Mixed content violations (catch patterns that are too loose)
        if candidate_matches and len(test_case) > 1:
            has_letters = any(c.isalpha() for c in test_case)
            has_digits = any(c.isdigit() for c in test_case)

            # If pattern expects only digits but accepts mixed content
            if '\\d' in pattern and not '[a-zA-Z]' in pattern and not '\\w' in pattern:
                if has_letters and has_digits:
                    return "Pattern accepts mixed letters/digits when expecting only digits"

            # If pattern expects only letters but accepts mixed content
            if '[a-zA-Z]' in pattern and '\\d' not in pattern and '[0-9]' not in pattern:
                if has_letters and has_digits:
                    return "Pattern accepts mixed letters/digits when expecting only letters"

        # CRITICAL: Format structure violations
        if 'ssn' in description.lower() or 'social security' in description.lower():
            if candidate_matches:
                if '000-00-0000' in test_case:
                    return "Pattern accepts invalid SSN (all zeros)"
                digits_only = ''.join(c for c in test_case if c.isdigit())
                if len(digits_only) != 9:
                    return f"Pattern accepts {len(digits_only)} digits for SSN (should be 9)"

        # CRITICAL: Unicode violations (often missed)
        if candidate_matches and any(ord(c) > 127 for c in test_case):
            if not any(keyword in description.lower() for keyword in ['unicode', 'international']):
                return "Pattern accepts non-ASCII characters without clear indication this is intended"

        # CRITICAL: Description-based violations
        if candidate_matches:
            # If description emphasizes precision but pattern seems loose
            if any(word in description.lower() for word in ['exactly', 'precise', 'format']):
                if ' ' in test_case or len(test_case) > 15:
                    return "Pattern accepts loose content when description emphasizes precision"

        return None  # No violation detected

    def _generate_structural_violations(self, pattern: str) -> Set[str]:
        """Generate violations based on pattern structure analysis"""
        violations = set()

        # Generate violations for common digit patterns
        if re.search(r'\\d\{\d+\}', pattern):
            # Extract digit quantifiers like \d{5}
            digit_quantifiers = re.findall(r'\\d\{(\d+)(?:,(\d+))?\}', pattern)
            for min_val, max_val in digit_quantifiers:
                min_count = int(min_val)
                # Too few digits
                if min_count > 1:
                    violations.add('1' * (min_count - 1))
                # Too many digits (if exact count specified)
                if not max_val:  # Exact count {n}
                    violations.add('1' * (min_count + 1))
                # Mixed characters
                if min_count >= 3:
                    violations.add('1' * (min_count - 1) + 'a')
                    violations.add('a' + '1' * (min_count - 1))

        # Generate violations for letter patterns
        if '[a-zA-Z]' in pattern:
            violations.update(['123', '12a', 'a12', 'test123'])

        # Generate violations for anchored patterns
        if pattern.startswith('^') and pattern.endswith('$'):
            # For anchored patterns, generate strings with extra content
            violations.update([
                'x12345',  # prefix
                '12345x',  # suffix
                ' 12345',  # space prefix
                '12345 ',  # space suffix
                'x12345x'  # both
            ])

        # Generate violations for specific formats
        if '-' in pattern:
            # For patterns with hyphens, try without hyphens
            violations.update(['12345678', '123456789'])
            # Or with wrong hyphen placement
            violations.update(['1234-5678', '12-345678'])

        return violations

    def _generate_common_violations(self, pattern: str) -> Set[str]:
        """Generate common types of violations"""
        violations = set()

        # Empty string (unless pattern allows it)
        violations.add("")

        # Single characters that commonly cause issues
        violations.update(["a", "1", " ", "!", "@", "_", "-", "."])

        # Common problematic strings
        violations.update([
            "abc123",
            "123abc",
            "   ",
            "...",
            "___",
            "---",
            "test string",
            "UPPERCASE",
            "lowercase",
            "MiXeDcAsE"
        ])

        # Special characters
        violations.update(self.special_chars[:5])

        return violations

    def _generate_length_violations(self, pattern: str) -> Set[str]:
        """Generate strings with problematic lengths"""
        violations = set()

        # Very short strings
        violations.add("")
        violations.add("a")
        violations.add("1")

        # Very long strings
        long_string = "a" * 100
        violations.add(long_string)
        violations.add("1" * 50)

        # Medium length with various characters
        violations.add("abcdefghijklmnop")
        violations.add("1234567890123456")

        return violations

    def _generate_character_violations(self, pattern: str) -> Set[str]:
        """Generate violations based on character classes in the pattern"""
        violations = set()

        # If pattern expects digits, provide letters
        if '\\d' in pattern or '[0-9]' in pattern:
            violations.update(["abc", "xyz", "ABC"])

        # If pattern expects letters, provide digits
        if '[a-z]' in pattern or '[A-Z]' in pattern or '[a-zA-Z]' in pattern:
            violations.update(["123", "456", "000"])

        # If pattern expects word characters, provide non-word chars
        if '\\w' in pattern:
            violations.update(["!!!", "@@@", "...", "   "])

        # If pattern expects specific character classes, violate them
        if '\\s' in pattern:  # Whitespace expected
            violations.update(["abc", "123"])

        # Unicode violations
        violations.update(["cafÃ©", "naÃ¯ve", "rÃ©sumÃ©"])

        return violations

    def _generate_boundary_violations(self, pattern: str) -> Set[str]:
        """Generate violations related to boundaries and anchoring"""
        violations = set()

        # If anchored, add extra content
        if pattern.startswith('^'):
            core = pattern[1:] if pattern[1:] else "test"
            violations.add(f" {core}")
            violations.add(f"x{core}")

        if pattern.endswith('$'):
            core = pattern[:-1] if pattern[:-1] else "test"
            violations.add(f"{core} ")
            violations.add(f"{core}x")

        # Multi-line violations
        violations.add("line1\nline2")
        violations.add("test\n")
        violations.add("\ntest")

        return violations

    def generate_mutation_based_negatives(self, positive_examples: List[str], count: int = 5) -> List[str]:
        """
        Generate negative strings by mutating positive examples

        Args:
            positive_examples: List of strings that DO match the regex
            count: Number of mutations to generate

        Returns:
            List of mutated strings that likely won't match
        """
        if not positive_examples:
            return []

        mutations = []

        for example in positive_examples[:count]:
            if not example:
                continue

            # Mutation strategies
            mutated = set()

            # Character substitution
            for i in range(len(example)):
                for new_char in ['x', '!', ' ', '0']:
                    if example[i] != new_char:
                        mutated_str = example[:i] + new_char + example[i + 1:]
                        mutated.add(mutated_str)

            # Character insertion
            for i in range(len(example) + 1):
                for new_char in ['x', '!', ' ', '0']:
                    mutated_str = example[:i] + new_char + example[i:]
                    mutated.add(mutated_str)

            # Character deletion
            for i in range(len(example)):
                mutated_str = example[:i] + example[i + 1:]
                mutated.add(mutated_str)

            # Case changes
            mutated.add(example.upper())
            mutated.add(example.lower())
            mutated.add(example.swapcase())

            # Add some mutations
            mutations.extend(list(mutated)[:3])

        return mutations[:count]


def test_enhanced_negative_generator():
    """Test the enhanced negative string generator with mutation-based examples"""
    generator = RegexNegativeGenerator()

    test_patterns = [
        (r'^\d{5}$', 'Matches exactly 5 numeric digits'),
        (r'\b\d{5}\b', 'Matches 5 digits with word boundaries'),
        (r'^[a-zA-Z]+$', 'Matches any string of only letters'),
        (r'^\d{3}-\d{2}-\d{4}$', 'Social Security Number format'),
    ]

    for pattern, description in test_patterns:
        print(f"\nPattern: {pattern}")
        print(f"Description: {description}")

        print("Enhanced positive examples:")
        try:
            positives = generator.generate_enhanced_positive_examples(pattern, count=5)
            for i, pos in enumerate(positives, 1):
                print(f"  {i}. '{pos}'")
        except Exception as e:
            print(f"  Error: {e}")

        print("Enhanced negative examples (with mutations):")
        try:
            negatives = generator.generate_enhanced_negative_examples(pattern, count=5)
            for i, neg in enumerate(negatives, 1):
                print(f"  {i}. '{neg}'")
        except Exception as e:
            print(f"  Error: {e}")

        print("Bidirectional verification test:")
        try:
            # Test against itself (should verify)
            is_verified, reason, used_verification = generator.enhanced_bidirectional_verification(
                pattern, pattern, pos_count=3, neg_count=3
            )
            print(f"  Result: {'VERIFIED' if is_verified else 'REJECTED'}")
            print(f"  Reason: {reason}")
        except Exception as e:
            print(f"  Error: {e}")


if __name__ == "__main__":
    test_enhanced_negative_generator()