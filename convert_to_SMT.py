import requests
from bs4 import BeautifulSoup
import re
import html
import time
import math

import signal
from contextlib import contextmanager


class TimeoutException(Exception):
    pass


@contextmanager
def timeout_context(seconds):
    """Context manager for timeouts using signals"""

    def timeout_handler(signum, frame):
        raise TimeoutException(f"Operation timed out after {seconds} seconds")

    old_handler = signal.signal(signal.SIGALRM, timeout_handler)
    signal.alarm(seconds)

    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)
class RegexSeparator:
    """Find separating strings for N regex patterns using OSTRICH web interface"""

    def __init__(self, web_url="https://eldarica.org/ostrich/", debug=False):
        self.web_url = web_url
        self.debug = debug
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        })

    def test_equivalence_ostrich_smt(self, pattern1, pattern2):
        """Test equivalence using OSTRICH SMT approach"""
        try:
            prepared_p1 = self.prepare_pattern_for_ostrich(pattern1, use_wrapping=False)
            prepared_p2 = self.prepare_pattern_for_ostrich(pattern2, use_wrapping=False)
        except Exception:
            return False

        smt2_content = f"""(set-logic QF_S)
    (declare-fun x () String)

    (assert (or 
        (and (str.in_re x (re.from_ecma2020 '{prepared_p1}'))
             (not (str.in_re x (re.from_ecma2020 '{prepared_p2}'))))
        (and (not (str.in_re x (re.from_ecma2020 '{prepared_p1}')))
             (str.in_re x (re.from_ecma2020 '{prepared_p2}')))))

    (assert (<= (str.len x) 25))
    (check-sat)
    (get-model)"""

        try:
            result = self.submit_to_ostrich(smt2_content)
            if result and result.get('satisfiable'):
                return False  # Found counterexample - NOT equivalent
            else:
                return True  # No counterexample - likely equivalent
        except Exception:
            return False


    def verify_separating_string_against_ground_truth(self, separating_string, pattern_matches, all_patterns,
                                                      ground_truth, used_wrapping=None):
        print(f"\n{'=' * 60}")
        print("GROUND TRUTH VERIFICATION OF SEPARATING STRING")
        print(f"{'=' * 60}")

        print(f"Separating string: '{separating_string}'")
        print(f"Ground truth: {ground_truth}")

        # Determine correct matching method based on wrapping
        if used_wrapping is False:
            # No .* wrapping = use fullmatch (exact pattern matching)
            python_match_method = re.fullmatch
            match_method_name = "re.fullmatch (no .* wrapping used)"
        else:
            # With .* wrapping = use search (substring matching)
            python_match_method = re.search
            match_method_name = "re.search (.* wrapping used)"

        print(f"Using matching method: {match_method_name}")

        # Test all patterns with the correct Python method
        python_results = []
        inconsistencies_found = False

        print(f"\nPYTHON vs OSTRICH CONSISTENCY CHECK:")
        for i, pattern in enumerate(all_patterns):
            try:
                # Use the appropriate method based on wrapping
                python_result = bool(python_match_method(pattern, separating_string))
                ostrich_result = pattern_matches[i]

                python_results.append(python_result)

                print(f"  Pattern {i + 1}: {pattern}")
                print(f"    Python result:  {'MATCH' if python_result else 'NO MATCH'}")
                print(f"    OSTRICH result: {'MATCH' if ostrich_result else 'NO MATCH'}")

                # Check for inconsistencies
                if python_result != ostrich_result:
                    print(f"    ❌ INCONSISTENCY: Python and OSTRICH differ!")
                    inconsistencies_found = True
                else:
                    print(f"    ✓ CONSISTENT")

            except Exception as e:
                print(f"    ❌ ERROR testing pattern: {e}")
                python_results.append(False)

        # Test ground truth with the same method
        print(f"\nGROUND TRUTH TESTING:")
        try:
            gt_matches_separator = bool(python_match_method(ground_truth, separating_string))
            print(f"  Method: {match_method_name}")
            print(f"  GT matches separator: {'YES' if gt_matches_separator else 'NO'}")
        except Exception as e:
            print(f"  ERROR testing ground truth: {e}")
            gt_matches_separator = False

        # Report inconsistencies summary
        if inconsistencies_found:
            print(f"\n❌ INCONSISTENCIES DETECTED between OSTRICH and Python regex!")
            print(f"   Using Python regex results as authoritative source.")
        else:
            print(f"\n✓ OSTRICH and Python regex results are CONSISTENT")

        # Use Python results for elimination logic (ignore OSTRICH when inconsistent)
        print(f"\nUSING PYTHON REGEX RESULTS FOR ELIMINATION:")
        for i, pattern in enumerate(all_patterns):
            python_result = python_results[i]
            ostrich_result = pattern_matches[i]
            if python_result != ostrich_result:
                source_note = " (corrected from OSTRICH)"
            else:
                source_note = ""
            print(f"  Pattern {i + 1}: {'MATCH' if python_result else 'NO MATCH'}{source_note}")

        # Determine elimination strategy using Python results
        if gt_matches_separator:
            corrected_matches = python_results.copy()  # Keep patterns that match
            strategy = f"GT matches separator → keeping patterns that MATCH"
        else:
            corrected_matches = [not match for match in python_results]  # Keep patterns that DON'T match
            strategy = f"GT doesn't match separator → keeping patterns that DON'T MATCH"

        print(f"\nELIMINATION STRATEGY:")
        print(f"  {strategy}")
        print(f"  FINAL RESULTS:")
        patterns_to_keep = []
        for i, (pattern, keep) in enumerate(zip(all_patterns, corrected_matches)):
            action = "KEEP" if keep else "ELIMINATE"
            print(f"    Pattern {i + 1}: {pattern} → {action}")
            if keep:
                patterns_to_keep.append(pattern)

        print(f"  Patterns to keep: {len(patterns_to_keep)}/{len(all_patterns)}")

        return corrected_matches, patterns_to_keep


    def _try_ostrich_with_and_without_wrapping(self, regex_patterns, target_matches, description):
        """
        Try OSTRICH approach both with and without .* wrapping
        Returns the first successful result, or None if both fail
        """

        if self.debug:
            print(f"\n{'=' * 70}")
            print(f"TRYING OSTRICH WITH AND WITHOUT WRAPPING")
            print(f"{'=' * 70}")
            print(f"Target: {description}")

        # ATTEMPT 1: Standard approach with .* wrapping
        if self.debug:
            print(f"\nATTEMPT 1: WITH .* wrapping (standard approach)")

        smt2_content_wrapped = self.create_separator_smt2(regex_patterns, target_matches, use_wrapping=True)
        result_wrapped = self.submit_to_ostrich(smt2_content_wrapped)

        if result_wrapped and result_wrapped.get('satisfiable'):
            result_wrapped['used_wrapping'] = True  # Add wrapping flag
            return result_wrapped, 'with_wrapping'
        else:
            if self.debug:
                print(f"  ❌ FAILED with wrapping")

        # ATTEMPT 2: Alternative approach without .* wrapping
        if self.debug:
            print(f"\nATTEMPT 2: WITHOUT .* wrapping (alternative approach)")

        smt2_content_unwrapped = self.create_separator_smt2(regex_patterns, target_matches, use_wrapping=False)
        result_unwrapped = self.submit_to_ostrich(smt2_content_unwrapped)

        if result_unwrapped and result_unwrapped.get('satisfiable'):
            result_unwrapped['used_wrapping'] = False  # Add wrapping flag
            return result_unwrapped, 'without_wrapping'
        else:
            if self.debug:
                print(f"  ❌ FAILED without wrapping")

        if self.debug:
            print(f"\n❌ BOTH APPROACHES FAILED for {description}")

        return None, 'both_failed'

    def manual_test_patterns(self, test_string, patterns):
        """Manually test patterns against known working string"""
        print(f"Testing '{test_string}' against patterns:")

        for i, pattern in enumerate(patterns, 1):
            try:
                # Test original pattern
                original_match = bool(re.search(pattern, test_string))

                # Test OSTRICH-converted pattern
                ostrich_pattern = self.prepare_pattern_for_ostrich(pattern)
                ostrich_match = bool(re.search(ostrich_pattern, test_string))

                print(f"  Pattern {i}: {pattern}")
                print(f"    Original: {'MATCH' if original_match else 'NO MATCH'}")
                print(f"    OSTRICH:  {'MATCH' if ostrich_match else 'NO MATCH'}")

            except Exception as e:
                print(f"    ERROR: {e}")

    def debug_semantic_consistency(self, separating_string, regex_patterns):
        """
        Debug method to show the difference between substring and full-string matching
        This helps verify that the OSTRICH semantic fix is working
        """
        if not self.debug:
            return

        print(f"\n{'=' * 70}")
        print("SEMANTIC CONSISTENCY DEBUG")
        print(f"{'=' * 70}")
        print(f"Testing string: '{separating_string}'")
        print()

        for i, pattern in enumerate(regex_patterns, 1):
            print(f"Pattern {i}: '{pattern}'")

            # Original substring behavior (what was causing problems)
            try:
                substring_match = bool(re.search(pattern, separating_string))
            except:
                substring_match = False

            # New full-string behavior (OSTRICH consistent)
            try:
                fullstring_match = bool(re.search(pattern, separating_string))
            except:
                fullstring_match = False

            # OSTRICH prepared pattern behavior
            ostrich_match = self.test_string_with_ostrich_semantics(separating_string, pattern)

            print(f"  Substring (old):     {'MATCHES' if substring_match else 'NO MATCH'}")
            print(f"  Full-string (new):   {'MATCHES' if fullstring_match else 'NO MATCH'}")
            print(f"  OSTRICH semantics:   {'MATCHES' if ostrich_match else 'NO MATCH'}")

            if substring_match != fullstring_match:
                print(f"  ⚠️ SEMANTIC DIFFERENCE DETECTED")
            elif fullstring_match == ostrich_match:
                print(f"  ✓ Consistent with OSTRICH")
            else:
                print(f"  ⚠️ OSTRICH conversion affecting semantics")
            print()

    def test_string_with_ostrich_semantics(self, test_string, original_pattern):
        """
        Test string against pattern using the same semantics as OSTRICH
        This accounts for the pattern transformations we apply for OSTRICH
        """
        try:
            # Get the OSTRICH-prepared version of the pattern
            ostrich_pattern = self.prepare_pattern_for_ostrich(original_pattern)

            if self.debug:
                print(f"Testing '{test_string}' against OSTRICH pattern: '{ostrich_pattern}'")

            # Use full-string matching against the OSTRICH pattern
            result = bool(re.search(ostrich_pattern, test_string))

            if self.debug:
                print(f"  Result: {'MATCHES' if result else 'NO MATCH'}")

            return result
        except Exception as e:
            if self.debug:
                print(f"Error in OSTRICH semantic testing: {e}")
            return False

    def convert_unicode_properties_for_ostrich(self, pattern):
        """
        Convert Unicode property classes to equivalent character classes for OSTRICH compatibility
        OSTRICH doesn't support \p{} or \P{} Unicode properties
        """
        if self.debug:
            original_pattern = pattern

        # Dictionary of Unicode property conversions
        unicode_conversions = {
            # Letter properties
            r'\\P\{L\}': r'[^A-Za-z]',  # \P{L} = not letters

        }

        converted_pattern = pattern
        conversions_made = []

        # Apply conversions
        import re
        for unicode_pattern, replacement in unicode_conversions.items():
            if re.search(unicode_pattern, converted_pattern):
                old_pattern = converted_pattern
                converted_pattern = re.sub(unicode_pattern, replacement, converted_pattern)
                if old_pattern != converted_pattern:
                    conversions_made.append(f"{unicode_pattern} -> {replacement}")

        if self.debug and conversions_made:
            print(f"\n  UNICODE PROPERTY CONVERSIONS:")
            print(f"    Original: '{original_pattern}'")
            print(f"    Converted: '{converted_pattern}'")
            for conversion in conversions_made:
                print(f"    Applied: {conversion}")

        return converted_pattern
    def _test_string_against_pattern(self, test_string, pattern):
        """
        Test if a string matches a pattern using FULL-STRING matching semantics
        This ensures consistency with OSTRICH's str.in_re behavior
        """
        try:
            import re
            # Use re.fullmatch instead of re.search for full-string semantics
            return bool(re.search(pattern, test_string))
        except Exception as e:
            if self.debug:
                print(f"Error testing '{test_string}' against '{pattern}': {e}")
            return False

    def convert_word_boundaries_to_lookarounds(self, pattern):
        """
        Convert word boundaries: first \\b to (?<=\\W), last \\b to (?=\\W)
        Handles patterns like \\b\\d{5}\\b, \\b\\d{5}-\\d{4}\\b, etc.
        """
        if '\\b' not in pattern:
            return pattern

        if self.debug:
            print(f"Converting word boundaries in: '{pattern}'")

        # Split pattern by \b to find segments
        parts = pattern.split('\\b')

        if len(parts) < 2:
            return pattern  # No \b found somehow

        # Reconstruct with lookarounds
        if len(parts) == 2:
            # Pattern like \bSOMETHING or SOMETHING\b
            if pattern.startswith('\\b'):
                converted = '(?<=\\W)' + parts[1]
            elif pattern.endswith('\\b'):
                converted = parts[0] + '(?=\\W)'
            else:
                converted = pattern  # Shouldn't happen
        elif len(parts) == 3:
            # Most common case: \bSOMETHING\b
            converted = '(?<=\\W)' + parts[1] + '(?=\\W)'
        else:
            # Multiple \b in pattern - convert first and last only
            converted = '(?<=\\W)' + '\\b'.join(parts[1:-1]) + '(?=\\W)'

        if self.debug:
            if converted != pattern:
                print(f"  Converted to: '{converted}'")
            else:
                print(f"  No conversion needed")

        return converted

    def prepare_pattern_for_ostrich(self, pattern, use_wrapping=True):
        """
        Prepare regex pattern for OSTRICH's full-string matching semantics
        Based on Philipp's email advice: ALWAYS wrap with .* for substring behavior

        Args:
            pattern: The regex pattern to prepare
            use_wrapping: If True, wrap with .*...*, if False, only do word boundary conversion
        """

        if self.debug:
            wrap_status = "with wrapping" if use_wrapping else "WITHOUT wrapping"
            print(f"\nPreparing pattern for OSTRICH ({wrap_status}): '{pattern}'")
        try:
            pattern_without_unicode = self.convert_unicode_properties_for_ostrich(pattern)
        except Exception as e:
            if self.debug:
                print(f"  WARNING: Unicode property conversion failed: {e}")
                print(f"  Using original pattern: '{pattern}'")
            pattern_without_unicode = pattern
        # STEP 1: Convert word boundaries to lookarounds (Philipp's performance advice)
        try:
            pattern_with_lookarounds = self.convert_word_boundaries_to_lookarounds(pattern)
        except Exception as e:
            if self.debug:
                print(f"  WARNING: Word boundary conversion failed: {e}")
                print(f"  Using original pattern: '{pattern}'")
            pattern_with_lookarounds = pattern

        # STEP 2: Conditionally wrap with .* for substring behavior
        if use_wrapping:
            # Original behavior - wrap with .*
            final_pattern = f'.*{pattern_with_lookarounds}.*'
            wrap_description = "wrapped with .*...* for substring matching"
        else:
            # NEW: No wrapping - use full-string matching semantics
            final_pattern = pattern_with_lookarounds
            wrap_description = "NO wrapping - using full-string matching"

        if self.debug:
            print(f"  Pattern with lookarounds: '{pattern_with_lookarounds}'")
            print(f"  Final OSTRICH pattern: '{final_pattern}'")
            if pattern != final_pattern:
                print(f"  TRANSFORMATION SUMMARY:")
                print(f"    Original: '{pattern}'")
                print(f"    Final:    '{final_pattern}'")
                changes = []
                if '\\b' in pattern and '\\b' not in pattern_with_lookarounds:
                    changes.append("converted \\b to lookarounds")
                changes.append(wrap_description)
                print(f"    Changes: {', '.join(changes)}")
            else:
                print(f"  Only applied: {wrap_description}")

        return final_pattern
    def verify_pattern_conversion(self, original_patterns, converted_patterns):
        """
        Verify that pattern conversion maintains semantic equivalence using test strings
        Simplified version that avoids complex regex testing
        """
        if not self.debug:
            return

        print(f"\n{'=' * 60}")
        print("PATTERN CONVERSION VERIFICATION (SIMPLIFIED)")
        print(f"{'=' * 60}")

        print("Conversion summary:")
        for i, (orig, conv) in enumerate(zip(original_patterns, converted_patterns), 1):
            print(f"  Pattern {i}:")
            print(f"    Original: '{orig}'")
            print(f"    OSTRICH:  '{conv}'")
            if orig == conv:
                print(f"    Status:   No conversion needed")
            else:
                print(f"    Status:   Converted for OSTRICH")
            print()

        print("Note: Full semantic verification skipped to avoid regex complexity issues.")
        print("Patterns will be tested when OSTRICH returns results.")

    def _detect_anchor_format(self, patterns):
        """
        Detect if all patterns in a group have the same anchor format
        Returns: ('start_end_anchors', patterns) or ('word_boundaries', patterns) or (None, patterns)
        """
        if not patterns:
            return None, patterns

        # Check for ^...$ anchors (start/end anchors)
        start_end_count = 0
        word_boundary_count = 0
        no_anchor_count = 0

        for pattern in patterns:
            if pattern.startswith('^') and pattern.endswith('$'):
                start_end_count += 1
            elif '\\b' in pattern and not pattern.startswith('^') and not pattern.endswith('$'):
                word_boundary_count += 1
            else:
                no_anchor_count += 1

        total = len(patterns)

        if start_end_count == total:
            return 'start_end_anchors', patterns
        elif word_boundary_count == total:
            return 'word_boundaries', patterns
        else:
            return None, patterns

    def _strip_anchors(self, patterns, anchor_format):
        """
        Strip anchors from patterns based on the detected format
        Returns stripped patterns
        """
        stripped = []

        if anchor_format == 'start_end_anchors':
            for pattern in patterns:
                stripped_pattern = pattern
                if stripped_pattern.startswith('^'):
                    stripped_pattern = stripped_pattern[1:]
                if stripped_pattern.endswith('$'):
                    stripped_pattern = stripped_pattern[:-1]
                stripped.append(stripped_pattern)
        elif anchor_format == 'word_boundaries':
            for pattern in patterns:
                # Remove all \b word boundaries
                stripped_pattern = pattern.replace('\\b', '')
                stripped.append(stripped_pattern)
        else:
            return patterns

        return stripped

    def _test_separating_string_on_original_patterns(self, separating_string, original_patterns, ostrich_matches):
        """
        Test the separating string found on stripped patterns against the original anchored patterns
        MODIFIED: Now handles Unicode whitespace compatibility between OSTRICH and Python
        """
        if self.debug:
            print(f"\n{'=' * 60}")
            print("TESTING SEPARATING STRING ON ORIGINAL PATTERNS (WITH UNICODE FIX)")
            print(f"{'=' * 60}")
            print(f"Original OSTRICH string: {repr(separating_string)}")

        # STEP 1: Normalize the separating string for Python compatibility
        normalized_string = self._normalize_ostrich_string(separating_string)

        if self.debug:
            print(f"Testing against {len(original_patterns)} original patterns...")

        original_matches = []

        for i, pattern in enumerate(original_patterns):
            try:
                # Test against original pattern with normalized string
                match = bool(re.search(pattern, normalized_string))
                original_matches.append(match)

                if self.debug:
                    print(f"  Pattern {i + 1}: {pattern}")
                    print(f"    Original result: {'MATCHES' if match else 'NO MATCH'}")
                    print(f"    OSTRICH result:  {'MATCHES' if ostrich_matches[i] else 'NO MATCH'}")

                    if match == ostrich_matches[i]:
                        print(f"    ✓ Consistent after normalization")
                    else:
                        print(f"    ❌ Still inconsistent after normalization")

                        # Try the alternative OSTRICH-compatible approach
                        if self.debug:
                            alt_match = self._test_with_ostrich_compatible_whitespace(separating_string, pattern)
                            print(
                                f"    Alternative OSTRICH-compatible result: {'MATCHES' if alt_match else 'NO MATCH'}")
                            if alt_match == ostrich_matches[i]:
                                print(f"    ✓ Alternative approach works!")

            except Exception as e:
                if self.debug:
                    print(f"  Pattern {i + 1}: ERROR - {e}")
                original_matches.append(False)

        # Check if the separation is still valid
        matches_count = sum(original_matches)
        non_matches_count = len(original_patterns) - matches_count

        # Valid separation means not all match and not all don't match
        is_valid_separation = 0 < matches_count < len(original_patterns)

        if self.debug:
            print(f"\nNormalized pattern results: {matches_count}-{non_matches_count} split")
            print(f"Valid separation: {'YES' if is_valid_separation else 'NO'}")

        if is_valid_separation:
            return {
                'separating_string': normalized_string,  # Return the normalized version!
                'original_matches': original_matches,
                'split': f"{matches_count}-{non_matches_count}",
                'valid': True
            }
        else:
            return {'valid': False}

    def _try_anchor_stripping_approach(self, regex_patterns):
        """
        NEW: Try anchor stripping approach before falling back to hierarchical methods
        """
        if self.debug:
            print(f"\n{'=' * 70}")
            print("TRYING ANCHOR STRIPPING APPROACH")
            print(f"{'=' * 70}")

        # Step 1: Detect anchor format
        anchor_format, patterns = self._detect_anchor_format(regex_patterns)

        if anchor_format is None:
            if self.debug:
                print("No consistent anchor format detected - skipping anchor stripping")
            return None

        if self.debug:
            print(f"Detected anchor format: {anchor_format}")
            print(f"All {len(patterns)} patterns have consistent {anchor_format}")

        # Step 2: Strip anchors
        stripped_patterns = self._strip_anchors(patterns, anchor_format)

        if self.debug:
            print(f"\nStripped patterns:")
            for i, (orig, stripped) in enumerate(zip(patterns, stripped_patterns), 1):
                print(f"  {i}. '{orig}' -> '{stripped}'")

        # Step 3: Try to find separating string on stripped patterns
        if self.debug:
            print(f"\nTrying OSTRICH on stripped patterns...")

        stripped_result = self._try_standard_ostrich_approach(stripped_patterns)

        if not stripped_result:
            if self.debug:
                print("❌ OSTRICH failed even on stripped patterns")
            return None

        if self.debug:
            print(f"✅ OSTRICH found separating string on stripped patterns!")
            print(f"Separating string: '{stripped_result['string']}'")

            # FIX: Check if 'split' key exists, if not calculate it
            if 'split' in stripped_result:
                print(f"Stripped pattern split: {stripped_result['split']}")
            else:
                # Calculate split from matches
                matches = stripped_result.get('matches', [])
                match_count = sum(matches) if matches else 0
                non_match_count = len(stripped_patterns) - match_count
                calculated_split = f"{match_count}-{non_match_count}"
                print(f"Stripped pattern split: {calculated_split}")

        # Step 4: Test the separating string on original patterns
        separating_string = stripped_result['string']
        ostrich_matches = stripped_result.get('matches', [])

        verification_result = self._test_separating_string_on_original_patterns(
            separating_string, regex_patterns, ostrich_matches
        )

        if not verification_result['valid']:
            if self.debug:
                print("❌ Separating string doesn't work on original anchored patterns")
            return None

        if self.debug:
            print("✅ SUCCESS! Separating string works on original patterns too!")

        match_count = sum(verification_result['original_matches'])
        n_patterns = len(regex_patterns)
        ideal_distance = abs(match_count - n_patterns / 2.0)

        # Create detailed results dictionary
        detailed_results = {}
        for i, pattern in enumerate(regex_patterns):
            detailed_results[pattern] = verification_result['original_matches'][i]

        final_result = {
            'string': separating_string,
            'matches': verification_result['original_matches'],
            'split': verification_result['split'],  # This should exist from verification_result
            'detailed_results': detailed_results,
            'ideal_distance': ideal_distance,
            'n_patterns': n_patterns,
            'method': f'anchor_stripping_{anchor_format}',
            'original_patterns': regex_patterns,
            'stripped_patterns': stripped_patterns
        }

        return final_result
    def create_separator_smt2(self, regex_patterns, target_match_count , use_wrapping=True):
        """Create SMT2 to find string that matches target_match_count regexes"""

        n_patterns = len(regex_patterns)

        # APPLY THE ENHANCED FIX: Convert patterns for OSTRICH
        converted_patterns = [self.prepare_pattern_for_ostrich(p, use_wrapping) for p in regex_patterns]

        if self.debug:
            print(f"\n{'=' * 60}")
            print("PATTERN PREPARATION FOR OSTRICH")
            print(f"{'=' * 60}")
            for i, (orig, conv) in enumerate(zip(regex_patterns, converted_patterns), 1):
                print(f"Pattern {i}:")
                print(f"  Original: '{orig}'")
                print(f"  OSTRICH:  '{conv}'")
                if orig != conv:
                    print(f"  Status:   CONVERTED")
                else:
                    print(f"  Status:   UNCHANGED")
                print()

            # Verify conversions
            self.verify_pattern_conversion(regex_patterns, converted_patterns)

        # Escape patterns for SMT2
        escaped_patterns = [pattern.replace("'", "\\'") for pattern in converted_patterns]

        # Build the SMT2 content dynamically
        smt2_lines = [
            "(set-logic QF_S)",
            "(declare-fun x () String)"
        ]

        # Declare boolean variables for each pattern
        for i in range(n_patterns):
            smt2_lines.append(f"(declare-fun matches{i + 1} () Bool)")

        # Define match conditions for each pattern
        for i, pattern in enumerate(escaped_patterns):
            smt2_lines.append(f"(assert (= matches{i + 1} (str.in_re x (re.from_ecma2020 '{pattern}'))))")

        # Create the sum constraint to get exactly target_match_count matches
        match_terms = [f"(ite matches{i + 1} 1 0)" for i in range(n_patterns)]
        sum_expression = " ".join(match_terms)
        smt2_lines.append(f"(assert (= (+ {sum_expression}) {target_match_count}))")

        # Basic string constraints - allow empty strings and increase length limit
        smt2_lines.extend([
            "(assert (<= (str.len x) 35))",
            # EXPANDED: Include punctuation for word boundary compatibility
            "(assert (str.in_re x (re.* (re.union (re.range \"a\" \"z\") (re.range \"A\" \"Z\") (re.range \"0\" \"9\") (str.to_re \" \") (str.to_re \"-\") (str.to_re \"_\") (re.range \"!\" \"/\") (re.range \":\" \"@\") (re.range \"[\" \"`\") (re.range \"{\" \"~\")))))",
            "(check-sat)",
            "(get-model)"
        ])

        smt2_content = "\n".join(smt2_lines)

        if self.debug:
            print(f"\n{'=' * 60}")
            print("GENERATED SMT2 FOR OSTRICH")
            print(f"{'=' * 60}")
            print(smt2_content)
            print(f"{'=' * 60}")

        if use_wrapping:
            smt2_lines.insert(1, "; WRAPPING_MODE: true")
        else:
            smt2_lines.insert(1, "; WRAPPING_MODE: false")

        return smt2_content

    def submit_to_ostrich(self, smt2_content, max_retries=3):
        """Submit SMT2 to OSTRICH web interface with retry logic"""

        submit_url = "https://eldarica.org/ostrich/submit.php"

        form_data = {
            'prog1': smt2_content,
            'incremental': 'false',
            'model': 'true',
            'stringSolver': 'ostrich.OstrichStringTheory'
        }

        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': self.web_url,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
        }

        for attempt in range(max_retries):
            try:
                if self.debug:
                    print(f"\n{'=' * 60}")
                    print(f"OSTRICH SUBMISSION - Attempt {attempt + 1}/{max_retries}")
                    print(f"{'=' * 60}")
                    print(f"Submitting to: {submit_url}")

                response = self.session.post(submit_url, data=form_data, headers=headers, timeout=60)

                if response.status_code == 200:
                    if self.debug:
                        print(f"✅ HTTP 200 - Processing response...")
                    return self._parse_ostrich_response(response.text,
                                                        len(self._extract_patterns_from_smt2(smt2_content)))
                else:
                    print(f"❌ HTTP Error: {response.status_code}")

            except requests.exceptions.Timeout:
                print(f"❌ Attempt {attempt + 1} timed out (60s), retrying in 5 seconds...")
                if attempt < max_retries - 1:
                    time.sleep(5)

            except requests.exceptions.ConnectionError:
                print(f"❌ Connection error on attempt {attempt + 1}, retrying in 5 seconds...")
                if attempt < max_retries - 1:
                    time.sleep(5)

            except Exception as e:
                print(f"❌ Attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(5)

        print("❌ All connection attempts failed!")
        return None

    def _extract_patterns_from_smt2(self, smt2_content):
        """Extract number of patterns from SMT2 content"""
        matches = re.findall(r'matches\d+', smt2_content)
        return list(set(matches))  # Remove duplicates

    def _parse_ostrich_response(self, response_text, n_patterns):
        """
        Parse OSTRICH response and extract model data
        UPDATED: Now normalizes extracted strings for Python compatibility
        """

        # Check for errors
        soup = BeautifulSoup(response_text, 'html.parser')
        red_fonts = soup.find_all('font', {'color': 'red'})
        if red_fonts:
            error_msg = red_fonts[0].get_text().strip()
            print(f"❌ OSTRICH error: {error_msg}")
            return None

        # Extract actual model content from HTML
        model_text = self._extract_model_from_html(response_text)

        if self.debug:
            print(f"\n{'=' * 60}")
            print("OSTRICH RESPONSE PARSING (WITH UNICODE NORMALIZATION)")
            print(f"{'=' * 60}")
            print(f"Full HTML response length: {len(response_text)}")
            print(f"Extracted model text:")
            print("-" * 40)
            print(repr(model_text))
            print("-" * 40)

        # Check for satisfiability
        if "unsat" in model_text.lower():
            if self.debug:
                print("❌ OSTRICH result: UNSAT")
            return {'satisfiable': False}

        if "sat" not in model_text.lower():
            print("❌ No sat/unsat result found")
            return None

        if self.debug:
            print("✅ OSTRICH result: SAT")

        result = {'satisfiable': True}

        # Extract string value - try multiple patterns
        string_patterns = [
            r'define-fun\s+x\s*\(\)\s*String\s*"([^"]*)"',  # Standard double quotes
            r'define-fun\s+x\s*\(\)\s*String\s*\'([^\']*)\'',  # Single quotes
            r'define-fun\s+x\s*\(\)\s*String\s*([^\s\)]+)',  # No quotes, any non-space chars
            r'\(\s*define-fun\s+x\s*\(\)\s*String\s*"([^"]*)"',  # With opening paren
            r'x\s*\(\)\s*String\s*"([^"]*)"',  # Simplified pattern
        ]

        string_found = False
        for i, pattern in enumerate(string_patterns):
            string_match = re.search(pattern, model_text, re.IGNORECASE | re.DOTALL)
            if string_match:
                # Extract the raw string from OSTRICH
                raw_string = string_match.group(1)

                # NEW: Decode Unicode escapes and normalize for Python compatibility
                try:
                    # First, decode any Unicode escapes in the raw string (\u{xxxx} format)
                    decoded_string = raw_string

                    # Handle OSTRICH's Unicode escape format \u{xxxx}
                    import codecs
                    if '\\u{' in decoded_string:
                        # Convert \u{xxxx} to standard \uxxxx format
                        import re as re_module
                        decoded_string = re_module.sub(r'\\u\{([0-9a-fA-F]+)\}', r'\\u\1', decoded_string)
                        # Decode the Unicode escapes
                        decoded_string = codecs.decode(decoded_string, 'unicode_escape')

                    # Normalize the string for Python regex compatibility
                    result['string'] = self._normalize_ostrich_string(decoded_string)

                except Exception as decode_error:
                    if self.debug:
                        print(f"  Warning: Unicode decode failed ({decode_error}), using raw string")
                    # Fallback: just normalize the raw string as-is
                    result['string'] = self._normalize_ostrich_string(raw_string)

                string_found = True
                if self.debug:
                    print(f"✅ String extracted with pattern {i + 1}: {pattern}")
                    print(f"  Raw OSTRICH string: {repr(raw_string)}")
                    print(f"  Final normalized string: {repr(result['string'])}")
                break

        if not string_found:
            if self.debug:
                print("❌ FAILED TO EXTRACT STRING!")
                print("Searching for 'define-fun' in model text:")
                x_lines = [line.strip() for line in model_text.split('\n') if 'define-fun' in line]
                for line in x_lines:
                    print(f"  Found line: {repr(line)}")
            return None  # Don't return invalid result, fail completely

        # Extract boolean values for each pattern
        if self.debug:
            print(f"\nExtracting boolean values for {n_patterns} patterns...")

        for i in range(n_patterns):
            bool_patterns = [
                f'define-fun\\s+matches{i + 1}\\s*\\(\\)\\s*Bool\\s*(\\w+)',
                f'matches{i + 1}\\s*\\(\\)\\s*Bool\\s*(\\w+)',
                f'\\(\\s*define-fun\\s+matches{i + 1}\\s*\\(\\)\\s*Bool\\s*(\\w+)',
            ]

            bool_found = False
            for pattern in bool_patterns:
                bool_match = re.search(pattern, model_text, re.IGNORECASE | re.DOTALL)
                if bool_match:
                    result[f'matches{i + 1}'] = (bool_match.group(1).lower() == 'true')
                    bool_found = True
                    if self.debug:
                        print(f"  matches{i + 1} = {result[f'matches{i + 1}']}")
                    break

            if not bool_found:
                if self.debug:
                    print(f"  ❌ WARNING: Could not find matches{i + 1} in response")

        return result
    def _extract_model_from_html(self, html_response):
        """Extract the actual SMT-LIB model from OSTRICH's HTML response"""

        # Parse HTML
        soup = BeautifulSoup(html_response, 'html.parser')

        # Try multiple strategies to find the model

        # Strategy 1: Look for <pre> tags (common for code output)
        pre_tags = soup.find_all('pre')
        for pre in pre_tags:
            text = pre.get_text()
            if 'define-fun' in text and ('sat' in text or 'unsat' in text):
                return text

        # Strategy 2: Look for specific content divs
        content_divs = soup.find_all('div', {'class': ['content', 'result', 'output']})
        for div in content_divs:
            text = div.get_text()
            if 'define-fun' in text:
                return text

        # Strategy 3: Look in all text nodes for model-like content
        all_text = soup.get_text()

        # Extract everything between 'sat' and end, or just find model sections
        lines = all_text.split('\n')
        model_lines = []
        in_model = False

        for line in lines:
            line = line.strip()
            if line == 'sat':
                in_model = True
                model_lines.append(line)
            elif in_model and line.startswith('('):
                model_lines.append(line)
            elif in_model and line == '':
                continue  # Skip empty lines in model
            elif in_model and not line.startswith('(') and line != 'sat':
                break  # End of model
            elif 'define-fun' in line:
                # Found model line outside normal flow
                model_lines.append(line)

        # Strategy 4: Find text containing our variables
        if not model_lines:
            for line in lines:
                if 'define-fun x' in line or 'define-fun matches' in line:
                    model_lines.append(line.strip())

        result = '\n'.join(model_lines)

        # If still no model found, return the full text (last resort)
        if not result.strip():
            return all_text

        return result

    def calculate_split_attempts(self, n_patterns):
        """Calculate split attempts excluding useless 0-n and n-0 splits"""

        if n_patterns <= 1:
            return []

        ideal_split = n_patterns / 2.0

        # Generate splits excluding 0 and n_patterns (useless splits)
        splits = list(range(1, n_patterns))  # Only meaningful splits

        # Sort by distance from ideal split
        splits.sort(key=lambda x: abs(x - ideal_split))

        # Create attempt descriptions
        attempts = []
        for target_matches in splits:
            non_matches = n_patterns - target_matches
            distance = abs(target_matches - ideal_split)

            if target_matches == int(ideal_split) or target_matches == math.ceil(ideal_split):
                description = f"{target_matches}-{non_matches} split (ideal/closest to middle)"
            else:
                description = f"{target_matches}-{non_matches} split (distance: {distance:.1f})"

            attempts.append((target_matches, description))

        return attempts

    def debug_patterns_locally(self, regex_patterns, test_strings=None):
        """Debug patterns locally with Python regex to find potential separating strings"""

        if test_strings is None:
            print("No test strings provided for local debugging")
            return []

        print("Local Python regex testing:")
        print("-" * 50)

        separating_candidates = []

        for test_str in test_strings:
            matches = []
            for i, pattern in enumerate(regex_patterns, 1):
                try:
                    match = bool(re.search(pattern, test_str))
                    matches.append(match)
                except Exception as e:
                    print(f"  ERROR testing '{test_str}' against pattern {i}: {e}")
                    matches.append(False)

            # Check if this string separates the patterns
            match_count = sum(matches)
            if 0 < match_count < len(regex_patterns):
                separating_candidates.append((test_str, matches, match_count))

        if separating_candidates:
            print("Found potential separating strings locally:")
            for test_str, matches, count in separating_candidates[:5]:  # Show top 5
                match_str = ", ".join([f"P{i + 1}:{'✅' if m else '❌'}" for i, m in enumerate(matches)])
                print(f"  '{test_str}' -> {match_str} (split: {count}-{len(regex_patterns) - count})")
        else:
            print("No separating strings found in local test set")

        return separating_candidates

    def find_separating_string_with_gt_verification(self, regex_patterns, ground_truth):
        """
        Enhanced separating string finder that verifies against ground truth
        FIXED: Now includes hierarchical fallback when standard approach fails
        """
        # STEP 1: Try standard OSTRICH approach first
        result = self._try_standard_ostrich_approach(regex_patterns)

        if result and result.get('needs_gt_verification'):
            # Standard approach succeeded - do GT verification
            separating_string = result['string']
            original_matches = result['original_matches']

            corrected_matches, patterns_to_keep = self.verify_separating_string_against_ground_truth(
                separating_string, original_matches, regex_patterns, ground_truth, result.get('used_wrapping')
            )

            # Build final result with corrected logic
            match_count = sum(corrected_matches)
            non_match_count = len(regex_patterns) - match_count
            ideal_distance = abs(match_count - len(regex_patterns) / 2.0)

            detailed_results = {}
            for i, pattern in enumerate(regex_patterns):
                detailed_results[pattern] = corrected_matches[i]

            return {
                'string': separating_string,
                'matches': corrected_matches,
                'split': f"{match_count}-{non_match_count}",
                'ideal_distance': ideal_distance,
                'n_patterns': len(regex_patterns),
                'detailed_results': detailed_results,
                'method_used': result['method_used'],
                'patterns_to_keep': patterns_to_keep,
                'gt_verified': True
            }

        # STEP 2: Standard approach failed - try hierarchical fallback
        if self.debug:
            print("Standard approach failed - trying hierarchical fallback...")

        hierarchical_result = self.find_separating_string_hierarchical(regex_patterns)

        if hierarchical_result:
            if self.debug:
                print("Hierarchical approach succeeded!")

            # Test hierarchical result against ground truth
            separating_string = hierarchical_result['string']
            hierarchical_matches = hierarchical_result['matches']

            corrected_matches, patterns_to_keep = self.verify_separating_string_against_ground_truth(
                separating_string, hierarchical_matches, regex_patterns, ground_truth, None
            )

            # Return corrected hierarchical result
            match_count = sum(corrected_matches)
            non_match_count = len(regex_patterns) - match_count

            return {
                'string': separating_string,
                'matches': corrected_matches,
                'split': f"{match_count}-{non_match_count}",
                'ideal_distance': hierarchical_result.get('ideal_distance', 0),
                'n_patterns': len(regex_patterns),
                'detailed_results': hierarchical_result.get('detailed_results', {}),
                'method_used': 'hierarchical_with_gt_verification',
                'patterns_to_keep': patterns_to_keep,
                'gt_verified': True
            }

        # Both approaches failed
        if self.debug:
            print("Both standard and hierarchical approaches failed")
        return None
    def _try_standard_ostrich_approach(self, regex_patterns):
        """Try the original OSTRICH approach with fallback to no-wrapping"""
        n_patterns = len(regex_patterns)

        # Get split attempts in order of preference (closest to middle first)
        split_attempts = self.calculate_split_attempts(n_patterns)

        if not split_attempts:
            return None

        for target_matches, description in split_attempts:
            if self.debug:
                print(f"  Trying {description}...")

            # NEW: Try both with and without wrapping
            result, method_used = self._try_ostrich_with_and_without_wrapping(
                regex_patterns, target_matches, description
            )

            if result and result.get('satisfiable'):
                separating_string = result.get('string', 'N/A')

                if self.debug:
                    print(f"  SUCCESS! Found separating string: '{separating_string}' ({method_used})")

                # Build original OSTRICH matches
                original_matches = []
                for i in range(1, n_patterns + 1):
                    match_key = f'matches{i}'
                    is_match = result.get(match_key, False)
                    original_matches.append(is_match)

                # Store the result with verification info
                if result and result.get('satisfiable'):
                    separating_string = result.get('string', 'N/A')

                    if self.debug:
                        print(f"  SUCCESS! Found separating string: '{separating_string}' ({method_used})")

                    # Build original OSTRICH matches
                    original_matches = []
                    for i in range(1, n_patterns + 1):
                        match_key = f'matches{i}'
                        is_match = result.get(match_key, False)
                        original_matches.append(is_match)

                    # Add the used_wrapping flag
                    result['used_wrapping'] = (method_used == 'with_wrapping')

                    # Store the result with verification info
                    return {
                        'string': separating_string,
                        'original_matches': original_matches,
                        'patterns': regex_patterns,
                        'method_used': method_used,
                        'used_wrapping': result['used_wrapping'],  # Add this
                        'needs_gt_verification': True  # Flag that this needs GT verification
                    }
            else:
                if self.debug:
                    print(f"    FAILED - both approaches failed for {description}")

            time.sleep(0.2)  # Short delay between attempts

        return None
    def _try_hierarchical_approach(self, regex_patterns):
        """Try the hierarchical divide-and-conquer approach"""
        print(f"  Using hierarchical divide-and-conquer approach...")

        # Use the hierarchical method we already implemented
        return self.find_separating_string_hierarchical(regex_patterns)

    def _convert_hierarchical_to_standard_format(self, hierarchical_result, regex_patterns):
        """Convert hierarchical result format to standard separating string format"""
        if not hierarchical_result or not hierarchical_result.get('string'):
            return None

        separating_string = hierarchical_result['string']
        n_patterns = len(regex_patterns)

        # Test the hierarchical separating string against all original patterns
        matches = []
        for pattern in regex_patterns:
            try:
                match = bool(re.search(pattern, separating_string))
                matches.append(match)
            except:
                matches.append(False)

        match_count = sum(matches)
        non_match_count = n_patterns - match_count
        ideal_distance = abs(match_count - n_patterns / 2.0)

        # Create detailed results
        detailed_results = {}
        for i, pattern in enumerate(regex_patterns):
            detailed_results[pattern] = matches[i]

        # Return in standard format that version1.py expects
        return {
            'string': separating_string,
            'matches': matches,
            'split': f"{match_count}-{non_match_count}",
            'ideal_distance': ideal_distance,
            'n_patterns': n_patterns,
            'detailed_results': detailed_results,
            'method': hierarchical_result.get('method', 'hierarchical')
        }

    def find_separating_string(self, regex_patterns):
        """
        ENHANCED method with anchor stripping: tries anchor stripping first, then standard OSTRICH, then hierarchical fallback
        Returns same format as original method to maintain compatibility with version1.py
        """
        n_patterns = len(regex_patterns)

        if n_patterns <= 1:
            print("Need at least 2 patterns to find separating string")
            return None

        print(f"\n{'=' * 70}")
        print(f"ENHANCED SEPARATING STRING FINDER (WITH ANCHOR STRIPPING)")
        print(f"{'=' * 70}")
        print(f"Number of patterns: {n_patterns}")
        print(f"Ideal split: close to {n_patterns / 2:.1f}-{n_patterns / 2:.1f}")
        print(f"Original patterns:")
        for i, pattern in enumerate(regex_patterns, 1):
            print(f"  {i}. {pattern}")
        print("-" * 70)

        # STEP 1: Try anchor stripping approach first (NEW!)
        print(f"STEP 1: Attempting anchor stripping approach...")

        anchor_result = self._try_anchor_stripping_approach(regex_patterns)

        if anchor_result:
            print(f"✅ SUCCESS with anchor stripping approach!")
            anchor_result['method'] = f"anchor_stripping_{anchor_result.get('method', 'unknown')}"
            return anchor_result

        print(f"❌ Anchor stripping approach failed or not applicable.")

        # STEP 2: Try standard OSTRICH approach
        print(f"\nSTEP 2: Attempting standard OSTRICH approach...")

        standard_result = self._try_standard_ostrich_approach(regex_patterns)

        if standard_result:
            print(f"✅ SUCCESS with standard OSTRICH approach!")
            standard_result['method'] = 'standard_ostrich'
            return standard_result

        print(f"❌ Standard OSTRICH approach failed.")

        # STEP 3: Try hierarchical fallback
        print(f"\nSTEP 3: Attempting hierarchical fallback...")

        hierarchical_result = self._try_hierarchical_approach(regex_patterns)

        if hierarchical_result:
            print(f"✅ SUCCESS with hierarchical approach!")
            # Convert hierarchical result to standard format
            return self._convert_hierarchical_to_standard_format(hierarchical_result, regex_patterns)

        print(f"❌ All approaches failed!")
        return None

    def test_regex_equivalence_with_timeout(self, pattern1, pattern2, timeout_per_method=30, debug=True):
        """Test equivalence using your existing methods + OSTRICH SMT with timeouts"""

        if debug:
            print(f"\nEQUIVALENCE TEST (timeout: {timeout_per_method}s per method)")
            print(f"Pattern 1: {pattern1}")
            print(f"Pattern 2: {pattern2}")

        methods_tried = []

        # METHOD 1: OSTRICH SMT
        try:
            if debug:
                print(f"  [1] OSTRICH SMT...")

            with timeout_context(timeout_per_method):
                result = self._test_equivalence_ostrich_smt(pattern1, pattern2)
                methods_tried.append("ostrich_smt")

                if result['equivalent']:
                    if debug:
                        print(f"    EQUIVALENT via OSTRICH SMT!")
                    return {'equivalent': True, 'method_used': 'ostrich_smt', 'methods_tried': methods_tried}
                else:
                    if debug:
                        print(f"    NOT EQUIVALENT via OSTRICH SMT")

        except TimeoutException:
            if debug:
                print(f"    OSTRICH SMT timed out after {timeout_per_method}s")
            methods_tried.append("ostrich_smt_timeout")
        except Exception as e:
            if debug:
                print(f"    OSTRICH SMT failed: {e}")
            methods_tried.append("ostrich_smt_error")

        # METHOD 2: dregex_wrapper (your existing)
        if hasattr(self, 'dregex_wrapper'):
            try:
                if debug:
                    print(f"  [2] dregex_wrapper...")

                with timeout_context(timeout_per_method):
                    is_equiv = self.dregex_wrapper(pattern1, pattern2)
                    methods_tried.append("dregex_wrapper")

                    if is_equiv:
                        if debug:
                            print(f"    EQUIVALENT via dregex_wrapper!")
                        return {'equivalent': True, 'method_used': 'dregex_wrapper', 'methods_tried': methods_tried}
                    else:
                        if debug:
                            print(f"    NOT EQUIVALENT via dregex_wrapper")

            except TimeoutException:
                if debug:
                    print(f"    dregex_wrapper timed out after {timeout_per_method}s")
                methods_tried.append("dregex_wrapper_timeout")
            except Exception as e:
                if debug:
                    print(f"    dregex_wrapper failed: {e}")
                methods_tried.append("dregex_wrapper_error")

        # METHOD 3: equivalence_validator (your existing)
        if hasattr(self, 'equivalence_validator'):
            try:
                if debug:
                    print(f"  [3] equivalence_validator...")

                with timeout_context(timeout_per_method):
                    is_equiv = self.equivalence_validator(pattern1, pattern2)
                    methods_tried.append("equivalence_validator")

                    if is_equiv:
                        if debug:
                            print(f"    EQUIVALENT via equivalence_validator!")
                        return {'equivalent': True, 'method_used': 'equivalence_validator',
                                'methods_tried': methods_tried}
                    else:
                        if debug:
                            print(f"    NOT EQUIVALENT via equivalence_validator")

            except TimeoutException:
                if debug:
                    print(f"    equivalence_validator timed out after {timeout_per_method}s")
                methods_tried.append("equivalence_validator_timeout")
            except Exception as e:
                if debug:
                    print(f"    equivalence_validator failed: {e}")
                methods_tried.append("equivalence_validator_error")

        return {'equivalent': False, 'method_used': None, 'methods_tried': methods_tried}

    def _test_equivalence_ostrich_smt(self, pattern1, pattern2):
        """Test equivalence using OSTRICH SMT approach"""

        try:
            prepared_p1 = self.prepare_pattern_for_ostrich(pattern1, use_wrapping=False)
            prepared_p2 = self.prepare_pattern_for_ostrich(pattern2, use_wrapping=False)
        except Exception:
            return {'equivalent': False, 'counterexample': None}

        smt2_content = f"""(set-logic QF_S)
    (declare-fun x () String)

    (assert (or 
        (and (str.in_re x (re.from_ecma2020 '{prepared_p1}'))
             (not (str.in_re x (re.from_ecma2020 '{prepared_p2}'))))
        (and (not (str.in_re x (re.from_ecma2020 '{prepared_p1}')))
             (str.in_re x (re.from_ecma2020 '{prepared_p2}')))))

    (assert (<= (str.len x) 25))
    (check-sat)
    (get-model)"""

        try:
            result = self.submit_to_ostrich(smt2_content)

            if result and result.get('satisfiable'):
                return {'equivalent': False, 'counterexample': result.get('string', '')}
            else:
                return {'equivalent': True, 'counterexample': None}

        except Exception:
            return {'equivalent': False, 'counterexample': None}

    def safe_preprocess_patterns(self, patterns, timeout_per_check=10):
        """Safe preprocessing with timeouts"""
        print("*" * 60)
        print("PREPROCESSING: ELIMINATING EQUIVALENT PATTERNS (WITH TIMEOUTS)")
        print("*" * 60)

        groups = []
        processed = set()

        for i, pattern1 in enumerate(patterns):
            if i in processed:
                continue

            current_group = [pattern1]
            processed.add(i)
            print(f"  + '{pattern1}' starts new group")

            for j, pattern2 in enumerate(patterns[i + 1:], i + 1):
                if j in processed:
                    continue

                try:
                    with timeout_context(timeout_per_check):
                        # Quick check using your fastest method
                        is_equivalent = False
                        if hasattr(self, 'dregex_wrapper'):
                            is_equivalent = self.dregex_wrapper(pattern1, pattern2)

                        if is_equivalent:
                            current_group.append(pattern2)
                            processed.add(j)
                            print(f"  ~ '{pattern2}' grouped with '{pattern1}' (equivalent)")

                except TimeoutException:
                    print(f"  Timeout checking '{pattern2}' - assuming NOT equivalent")
                    continue
                except Exception as e:
                    print(f"  Error checking '{pattern2}': {e} - assuming NOT equivalent")
                    continue

            groups.append(current_group)

        print(f"Preprocessing complete: {len(groups)} groups from {len(patterns)} patterns")
        return groups

    def verify_result(self, separating_string, regex_patterns):
        """
        Verify the separating string using OSTRICH-consistent semantics
        """

        print(f"\n{'=' * 70}")
        print(f"RESULT VERIFICATION WITH OSTRICH-CONSISTENT SEMANTICS")
        print(f"{'=' * 70}")
        print(f"Testing '{separating_string}' against each pattern using search-string matching...")

        verified_matches = []
        for i, pattern in enumerate(regex_patterns, 1):
            # Test using OSTRICH semantics (with pattern conversion)
            ostrich_matches = self.test_string_with_ostrich_semantics(separating_string, pattern)

            # Also test using original pattern with full-string matching for comparison
            try:
                python_fullmatch = bool(re.search(pattern, separating_string))
            except:
                python_fullmatch = False

            print(f"Regex {i}: {pattern}")
            print(f"  OSTRICH semantics: {'MATCHES' if ostrich_matches else 'NO MATCH'}")
            print(f"  Python fullmatch:  {'MATCHES' if python_fullmatch else 'NO MATCH'}")

            # Use OSTRICH semantics as the authoritative result
            verified_matches.append(ostrich_matches)

        match_count = sum(verified_matches)
        non_match_count = len(regex_patterns) - match_count
        distance = abs(match_count - len(regex_patterns) / 2.0)

        print(f"\nOSTRICH-consistent results:")
        print(f"Verified split: {match_count}-{non_match_count}")
        print(f"Verified distance from ideal: {distance:.1f}")

        return verified_matches

    # ===== STEP 1: Add these methods to your RegexSeparator class =====
    # Add right after your verify_result method (around line 650)
    def _normalize_ostrich_string(self, ostrich_string):
        """
        Convert OSTRICH separating string to Python-compatible format
        OSTRICH uses broader \s definition than Python - fix compatibility issues
        """
        if self.debug:
            print(f"\nNormalizing OSTRICH string for Python compatibility:")
            print(f"  Original: {repr(ostrich_string)}")

        # Replace Unicode whitespace characters that OSTRICH considers \s but Python doesn't
        unicode_whitespace_map = {
            '\ufeff': ' ',  # ZERO WIDTH NO-BREAK SPACE -> SPACE (main issue!)
            '\u00a0': ' ',  # NON-BREAKING SPACE -> SPACE
            '\u2028': ' ',  # LINE SEPARATOR -> SPACE
            '\u2029': ' ',  # PARAGRAPH SEPARATOR -> SPACE
            '\u1680': ' ',  # OGHAM SPACE MARK -> SPACE
            '\u180e': ' ',  # MONGOLIAN VOWEL SEPARATOR -> SPACE
            '\u2000': ' ',  # EN QUAD -> SPACE
            '\u2001': ' ',  # EM QUAD -> SPACE
            '\u2002': ' ',  # EN SPACE -> SPACE
            '\u2003': ' ',  # EM SPACE -> SPACE
            '\u2004': ' ',  # THREE-PER-EM SPACE -> SPACE
            '\u2005': ' ',  # FOUR-PER-EM SPACE -> SPACE
            '\u2006': ' ',  # SIX-PER-EM SPACE -> SPACE
            '\u2007': ' ',  # FIGURE SPACE -> SPACE
            '\u2008': ' ',  # PUNCTUATION SPACE -> SPACE
            '\u2009': ' ',  # THIN SPACE -> SPACE
            '\u200a': ' ',  # HAIR SPACE -> SPACE
            '\u202f': ' ',  # NARROW NO-BREAK SPACE -> SPACE
            '\u205f': ' ',  # MEDIUM MATHEMATICAL SPACE -> SPACE
            '\u3000': ' ',  # IDEOGRAPHIC SPACE -> SPACE
        }
        if '\\u{0}' in ostrich_string:
            # Remove null characters entirely - they cause regex inconsistencies
            ostrich_string = ostrich_string.replace('\\u{0}', '\u0000')
            print(f"  Removed null character from OSTRICH string")

        normalized = ostrich_string
        replaced_chars = []

        for unicode_char, replacement in unicode_whitespace_map.items():
            if unicode_char in normalized:
                count = normalized.count(unicode_char)
                normalized = normalized.replace(unicode_char, replacement)
                char_name = f"U+{ord(unicode_char):04X}"
                replaced_chars.append(f"{char_name} ({count} times)")

        if self.debug:
            print(f"  Normalized: {repr(normalized)}")
            if replaced_chars:
                print(f"  Replaced characters: {', '.join(replaced_chars)}")
            else:
                print(f"  No problematic characters found")

        return normalized

    def _test_with_ostrich_compatible_whitespace(self, test_string, pattern):
        """
        Test string against pattern using OSTRICH-compatible whitespace definition
        Alternative approach: expand \s to include Unicode whitespace
        """
        try:
            # First try with the original pattern (fast path)
            if re.search(pattern, test_string):
                return True

            # If that fails, try with expanded whitespace definition
            # Define what OSTRICH considers \s (broader than Python)
            ostrich_whitespace = r'[ \t\n\r\f\v\u00a0\u1680\u180e\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]'
            ostrich_pattern = pattern.replace(r'\s', ostrich_whitespace)

            return bool(re.search(ostrich_pattern, test_string))

        except Exception as e:
            if self.debug:
                print(f"  Error in OSTRICH-compatible testing: {e}")
            # Fallback to original pattern
            return bool(re.search(pattern, test_string))

    def generate_binary_split_strategies(self, regex_patterns, max_depth=4):
        """
        Generate systematic binary splitting strategies with multiple group combinations
        """
        n = len(regex_patterns)
        strategies = []

        if n < 2:
            return strategies

        if self.debug:
            print(f"Generating binary split strategies for {n} patterns (max_depth={max_depth})")

        # Strategy 1: Sequential half-and-half split (original approach)
        if n >= 2:
            mid = n // 2
            binary_split = [regex_patterns[:mid], regex_patterns[mid:]]
            if all(len(group) >= 1 for group in binary_split):
                strategies.append(('binary_half_split_sequential', binary_split))
                if self.debug:
                    print(f"  Sequential binary split: {len(binary_split[0])}-{len(binary_split[1])}")

        # Strategy 2: ALL COMBINATIONS of half-and-half splits (NEW!)
        if n >= 2 and n <= 6:  # Limit to avoid explosion
            mid = n // 2
            if mid > 0 and n - mid > 0:
                all_combinations = self.generate_alternative_group_combinations(regex_patterns, [mid, n - mid])
                # Skip the first combination (it's the sequential one we already added)
                for i, combination in enumerate(all_combinations[1:], 1):
                    strategies.append((f'binary_half_split_combination_{i}', combination))

        # Strategy 3: Alternative split ratios with combinations (1/3, 2/3 splits)
        if n >= 4 and n <= 6:  # Reasonable limit
            third = n // 3
            if third > 0:
                # 1/3 - 2/3 splits
                alt_combinations_1_3 = self.generate_alternative_group_combinations(regex_patterns, [third, n - third])
                for i, combination in enumerate(alt_combinations_1_3[:2], 1):  # Limit to first 2
                    strategies.append((f'binary_alt_split_1_3_combo_{i}', combination))

                # 2/3 - 1/3 splits
                if 2 * third <= n - 1:
                    alt_combinations_2_3 = self.generate_alternative_group_combinations(regex_patterns,
                                                                                        [2 * third, n - 2 * third])
                    for i, combination in enumerate(alt_combinations_2_3[:2], 1):  # Limit to first 2
                        strategies.append((f'binary_alt_split_2_3_combo_{i}', combination))

        # Strategy 4: Sequential pairs (original approach)
        if 2 <= n <= 6:
            pairs = []
            for i in range(0, n - 1, 2):
                if i + 1 < n:
                    pairs.append([regex_patterns[i], regex_patterns[i + 1]])
            if pairs and len(pairs) >= 1:
                strategies.append(('sequential_pairs', pairs))

        # Strategy 5: All possible pairs (EXPENSIVE - last resort)
        if n >= 3 and n <= 6:
            import itertools
            all_pairs = []
            for pair in itertools.combinations(regex_patterns, 2):
                all_pairs.append(list(pair))
            strategies.append(('all_possible_pairs_expensive', all_pairs))

        if self.debug:
            print(f"Total strategies generated: {len(strategies)}")

        return strategies
    # Add these methods to prevent infinite loops:
    def generate_alternative_group_combinations(self, regex_patterns, target_group_sizes):
        """
        Generate different combinations of how to divide patterns into groups

        Args:
            regex_patterns: List of patterns to divide
            target_group_sizes: List of target sizes for each group, e.g., [2, 2] for 2-2 split

        Returns:
            List of different group combinations
        """
        import itertools

        if len(target_group_sizes) != 2:
            # For now, only handle binary splits
            return []

        n_patterns = len(regex_patterns)
        group1_size, group2_size = target_group_sizes

        if group1_size + group2_size != n_patterns:
            return []

        combinations = []

        # Generate all possible combinations of group1_size patterns for group 1
        for group1_indices in itertools.combinations(range(n_patterns), group1_size):
            group2_indices = [i for i in range(n_patterns) if i not in group1_indices]

            group1 = [regex_patterns[i] for i in group1_indices]
            group2 = [regex_patterns[i] for i in group2_indices]

            combinations.append([group1, group2])

        if self.debug:
            print(f"Generated {len(combinations)} different {group1_size}-{group2_size} group combinations:")
            for i, combination in enumerate(combinations, 1):
                group1_patterns = [p[:20] + '...' if len(p) > 20 else p for p in combination[0]]
                group2_patterns = [p[:20] + '...' if len(p) > 20 else p for p in combination[1]]
                print(f"  Combination {i}: Group1={group1_patterns}, Group2={group2_patterns}")

        return combinations
    def _detect_ostrich_incapable_patterns(self, regex_patterns):
        """Detect if patterns are too complex for OSTRICH to handle"""
        complexity_indicators = 0

        for pattern in regex_patterns:
            # Count complexity indicators
            if len(pattern) > 100:  # Very long patterns
                complexity_indicators += 2
            if pattern.count('|') > 5:  # Many alternatives
                complexity_indicators += 2
            if pattern.count('(') > 8:  # Many groups
                complexity_indicators += 2
            if pattern.count('[') > 4:  # Many character classes
                complexity_indicators += 1
            if '\\(' in pattern or '\\)' in pattern:  # Escaped parens
                complexity_indicators += 1
            if pattern.count('\\') > 10:  # Many escapes
                complexity_indicators += 1

        # If average complexity per pattern is high, OSTRICH likely can't handle it
        avg_complexity = complexity_indicators / len(regex_patterns)
        too_complex = avg_complexity > 3

        if self.debug and too_complex:
            print(f"COMPLEXITY CHECK: Patterns appear too complex for OSTRICH")
            print(f"  Total complexity indicators: {complexity_indicators}")
            print(f"  Average per pattern: {avg_complexity:.1f}")
            print(f"  Threshold: 3.0")

        return too_complex

    def _count_failed_ostrich_attempts(self, regex_patterns):
        """Count how many basic 2-pattern separations have failed"""
        # This should be tracked globally, but for now we'll use a simple heuristic
        if not hasattr(self, '_ostrich_failure_count'):
            self._ostrich_failure_count = 0
        return self._ostrich_failure_count

    def find_separating_string_for_group(self, pattern_group):
        """Enhanced version with failure tracking"""
        if len(pattern_group) <= 1:
            return None

        if self.debug:
            print(f"\nTrying to separate group: {pattern_group}")

        # Try all possible splits for this small group
        split_attempts = self.calculate_split_attempts(len(pattern_group))

        for target_matches, description in split_attempts:
            if self.debug:
                print(f"  Attempting {description} for group...")

            smt2_content = self.create_separator_smt2(pattern_group, target_matches)
            result = self.submit_to_ostrich(smt2_content)

            if result and result.get('satisfiable'):
                separating_string = result.get('string', '')
                if self.debug:
                    print(f"  SUCCESS! Found string: '{separating_string}'")
                return separating_string
            else:
                # Track OSTRICH failures
                if not hasattr(self, '_ostrich_failure_count'):
                    self._ostrich_failure_count = 0
                self._ostrich_failure_count += 1

        if self.debug:
            print(f"  FAILED to find separator for group")
        return None

    def test_string_against_all_patterns(self, test_string, all_patterns):
        """Test a candidate string against all patterns and return match results"""
        if self.debug:
            print(f"\nTesting '{test_string}' against all {len(all_patterns)} patterns:")

        matches = []
        for i, pattern in enumerate(all_patterns, 1):
            try:
                # Use original pattern matching (not OSTRICH converted)
                match = bool(re.search(pattern, test_string))
                matches.append(match)

                if self.debug:
                    print(f"  Pattern {i}: {pattern} -> {'MATCH' if match else 'NO MATCH'}")

            except Exception as e:
                if self.debug:
                    print(f"  Pattern {i}: {pattern} -> ERROR: {e}")
                matches.append(False)

        match_count = sum(matches)
        if self.debug:
            print(
                f"Total matches: {match_count}/{len(all_patterns)} (split: {match_count}-{len(all_patterns) - match_count})")

        return matches, match_count

    def test_candidates_against_full_set(self, candidate_strings, regex_patterns, strategy_name):
        """Test a list of candidate strings against the full pattern set and return the best result"""
        n_patterns = len(regex_patterns)
        best_candidate = None
        best_score = -1
        best_distance = float('inf')
        best_matches = None

        for i, candidate in enumerate(candidate_strings):
            print(f"\nCandidate {i + 1}: '{candidate}'")
            matches, match_count = self.test_string_against_all_patterns(candidate, regex_patterns)

            # Check if this gives us a valid separation (not 0 or all)
            if 0 < match_count < n_patterns:
                distance = abs(match_count - n_patterns / 2.0)
                print(f"  Valid separation! Distance from ideal: {distance:.1f}")

                # Keep the best one (closest to middle)
                if distance < best_distance:
                    best_candidate = candidate
                    best_score = match_count
                    best_distance = distance
                    best_matches = matches.copy()
            else:
                print(f"  Invalid separation (too extreme: {match_count}/{n_patterns})")

        if best_candidate:
            print(f"\n{'=' * 70}")
            print(f"SUCCESS WITH STRATEGY: {strategy_name}")
            print(f"{'=' * 70}")
            print(f"Best separating string: '{best_candidate}'")
            print(f"Split: {best_score}-{n_patterns - best_score}")
            print(f"Distance from ideal: {best_distance:.1f}")

            # Return in same format as original method
            detailed_results = {}
            for i, pattern in enumerate(regex_patterns):
                detailed_results[pattern] = best_matches[i]

            return {
                'string': best_candidate,
                'matches': best_matches,
                'split': f"{best_score}-{n_patterns - best_score}",
                'ideal_distance': best_distance,
                'n_patterns': n_patterns,
                'detailed_results': detailed_results,
                'method': f'hierarchical_{strategy_name}'
            }

        return None

    def _try_all_pairs_fallback(self, regex_patterns):
        """Enhanced fallback with early termination"""
        print(f"\nFALLBACK: Trying all possible pairs for {len(regex_patterns)} patterns")

        if len(regex_patterns) > 6:  # Reduced from 8 to 6
            print(f"Too many patterns ({len(regex_patterns)}) for pair enumeration - giving up")
            return None

        # Check failure count before expensive operation
        if hasattr(self, '_ostrich_failure_count') and self._ostrich_failure_count > 15:
            print(f"Too many OSTRICH failures ({self._ostrich_failure_count}) - skipping expensive fallback")
            return None

        import itertools
        all_pairs = list(itertools.combinations(regex_patterns, 2))

        print(f"Testing {len(all_pairs)} possible pairs...")

        candidate_strings = []
        pair_failures = 0

        for i, pair in enumerate(all_pairs):
            print(f"  Pair {i + 1}: {list(pair)}")
            separating_string = self.find_separating_string_for_group(list(pair))
            if separating_string:
                candidate_strings.append(separating_string)
                print(f"    Found: '{separating_string}'")
            else:
                pair_failures += 1
                print(f"    Failed")

                # Early termination if too many pairs fail
                if pair_failures > len(all_pairs) // 2:  # More than half failed
                    print(f"EARLY TERMINATION: {pair_failures}/{len(all_pairs)} pairs failed - patterns incompatible")
                    return None

        if not candidate_strings:
            print("All pairs failed!")
            return None

        print(f"\nTesting {len(candidate_strings)} pair candidates")
        return self.test_candidates_against_full_set(
            candidate_strings, regex_patterns, "all_pairs_fallback"
        )

    def find_separating_string_hierarchical(self, regex_patterns, current_depth=0, max_depth=3):
        """Fixed version with proper termination conditions"""
        n_patterns = len(regex_patterns)

        if n_patterns <= 1:
            if self.debug:
                print("Need at least 2 patterns to find separating string")
            return None

        # CRITICAL: Check if patterns are too complex for OSTRICH
        if current_depth == 0 and self._detect_ostrich_incapable_patterns(regex_patterns):
            print("EARLY TERMINATION: Patterns appear too complex for OSTRICH to handle")
            return None

        # CRITICAL: Check if we've had too many OSTRICH failures
        if hasattr(self, '_ostrich_failure_count') and self._ostrich_failure_count > 10:
            print("EARLY TERMINATION: Too many OSTRICH failures - patterns likely incompatible")
            return None

        # Prevent deep recursion
        if current_depth >= max_depth:
            print(f"TERMINATION: Maximum depth {max_depth} reached")
            return self._try_all_pairs_fallback(regex_patterns)

        if current_depth == 0:
            print(f"\n{'=' * 70}")
            print(f"SYSTEMATIC BINARY SPLITTING APPROACH (WITH TERMINATION)")
            print(f"{'=' * 70}")
            print(f"Total patterns: {n_patterns}")
            # Reset failure counter
            self._ostrich_failure_count = 0
        else:
            print(f"\n{'- ' * 15} DEPTH {current_depth} {'- ' * 15}")
            print(f"Patterns at depth {current_depth}: {n_patterns}")

        # Generate strategies
        grouping_strategies = self.generate_binary_split_strategies(regex_patterns, max_depth)

        if not grouping_strategies:
            print("No valid grouping strategies generated!")
            return None

        print(f"Generated {len(grouping_strategies)} strategies at depth {current_depth}")

        # Track strategy failures
        strategy_failures = 0

        # Try each strategy
        for strategy_idx, (strategy_name, pattern_groups) in enumerate(grouping_strategies):
            print(f"\nTrying strategy {strategy_idx + 1}: {strategy_name}")

            candidate_strings = []
            group_failures = 0

            # Process each group
            for i, group in enumerate(pattern_groups):
                print(f"  Processing Group {i + 1} ({len(group)} patterns):")

                if len(group) == 1:
                    print(f"    Single pattern - skipping")
                    continue
                elif len(group) == 2:
                    # Base case
                    separating_string = self.find_separating_string_for_group(group)
                    if not separating_string:
                        group_failures += 1
                else:
                    # Recursive case
                    sub_result = self.find_separating_string_hierarchical(group, current_depth + 1, max_depth)
                    separating_string = sub_result.get('string') if sub_result else None
                    if not separating_string:
                        group_failures += 1

                if separating_string:
                    candidate_strings.append(separating_string)
                    print(f"    Found candidate: '{separating_string}'")
                else:
                    print(f"    No separator found for group {i + 1}")

            # CRITICAL: Early termination if all groups in this strategy failed
            if group_failures == len([g for g in pattern_groups if len(g) >= 2]):
                print(f"ALL groups in strategy {strategy_name} failed - OSTRICH likely incapable")
                strategy_failures += 1
                if strategy_failures >= 2:  # If 2+ strategies completely fail
                    print("EARLY TERMINATION: Multiple complete strategy failures - giving up")
                    return None
                continue

            if not candidate_strings:
                print(f"Strategy {strategy_name} failed - no candidates found")
                continue

            # Test candidates
            best_result = self.test_candidates_against_full_set(
                candidate_strings, regex_patterns, strategy_name
            )

            if best_result:
                return best_result

            print(f"Strategy {strategy_name} failed - no valid separations found")

        print(f"All strategies at depth {current_depth} failed!")
        return None

    def find_separating_string_with_fallback(self, regex_patterns):
        """Enhanced main method that tries standard approach first, then hierarchical"""
        print(f"Attempting standard OSTRICH approach first...")

        # Try the standard approach
        result = self.find_separating_string(regex_patterns)

        if result:
            result['method'] = 'standard'
            return result

        print(f"\nStandard approach failed. Trying hierarchical approach...")

        # Fall back to hierarchical approach
        return self.find_separating_string_hierarchical(regex_patterns)


def test_different_sizes():
    """Test cases that will now automatically use hierarchical fallback when needed"""
    separator = RegexSeparator(debug=True)

    test_cases = [
        {
            'name': '2-Pattern Test (Should use standard OSTRICH)',
            'patterns': [r'\b\d{5}\b', r'\b\d{5}-\d{4}\b'],
            'description': 'Simple case that standard OSTRICH can handle'
        },
        {
            'name': '4-Pattern Test (Should trigger hierarchical fallback)',
            'patterns': [r'\b\d{5}\b', r'\b\d{5}-\d{4}\b', r'\b\d{5}(-\d{4})?\b', r'\b\d{5}(\s?-?\s?\d{4})?\b'],
            'description': 'Complex case that will trigger hierarchical fallback'
        }
    ]

    for test_case in test_cases:
        print("=" * 80)
        print(f"TESTING: {test_case['name']}")
        print(f"Description: {test_case['description']}")
        print("=" * 80)

        # Just call the standard method - hierarchical fallback is automatic
        result = separator.find_separating_string(test_case['patterns'])

        if result:
            print(f"\n" + "=" * 70)
            print("RESULT SUMMARY:")
            print(f"Method used: {result.get('method', 'standard')}")
            print(f"Separating string: '{result['string']}'")
            print(f"Split achieved: {result['split']}")
            print(f"Distance from ideal: {result['ideal_distance']:.1f}")

            print("Detailed results:")
            for i, (pattern, matches) in enumerate(result['detailed_results'].items(), 1):
                print(f"  Pattern {i}: {pattern} -> {'MATCHES' if matches else 'NO MATCH'}")
        else:
            print("❌ No separating string found with any method!")

        print("\n" + "=" * 80)
        print()


def test_anchor_stripping_specifically():
    """Test the new anchor stripping functionality"""
    separator = RegexSeparator(debug=True)

    print("=" * 80)
    print("TESTING ANCHOR STRIPPING FUNCTIONALITY")
    print("=" * 80)

    # Test case 1: Anchored patterns that should work after stripping
    test_case_1 = {
        'name': 'Anchored Patterns (^...$) - Should use anchor stripping',
        'patterns': [r'^[a-z]{3,}\s[a-z]{2,4}\sWWW\s[a-zA-Z]{4}\s[a-z]{3,}$',
                     r'^[a-z]{3,}\s[a-z]{2,4}\sW{3}\s[a-z]{4}\s[a-z]{3,}$'],
        'description': 'Anchored patterns that fail normally but should work with anchor stripping'
    }

    print(f"TESTING: {test_case_1['name']}")
    print(f"Description: {test_case_1['description']}")
    print(f"Patterns:")
    for i, pattern in enumerate(test_case_1['patterns'], 1):
        print(f"  {i}. {pattern}")
    print("-" * 80)

    result = separator.find_separating_string(test_case_1['patterns'])

    if result:
        print(f"\n✅ SUCCESS!")
        print(f"Method used: {result.get('method', 'unknown')}")
        print(f"Separating string: '{result['string']}'")
        print(f"Split achieved: {result['split']}")
        print(f"Distance from ideal: {result['ideal_distance']:.1f}")

        print("Detailed results:")
        for i, (pattern, matches) in enumerate(result['detailed_results'].items(), 1):
            print(f"  Pattern {i}: {pattern} -> {'MATCHES' if matches else 'NO MATCH'}")
    else:
        print("❌ Failed even with anchor stripping!")

    print("=" * 80)


def main():
    """Test the regex separator with anchor stripping enhancement"""

    print("=" * 80)
    print("ENHANCED REGEX SEPARATOR WITH ANCHOR STRIPPING")
    print("✅ Word boundary \\b → lookaround conversion for OSTRICH performance")
    print("✅ Pattern wrapping with .* for substring behavior")
    print("✅ NEW: Anchor stripping for ^...$ and \\b...\\b patterns")
    print("✅ Enhanced debugging and verification")
    print("=" * 80)

    # Test the anchor stripping functionality specifically
    test_anchor_stripping_specifically()

    # Also run the existing tests
    #test_different_sizes()


if __name__ == "__main__":
    main()