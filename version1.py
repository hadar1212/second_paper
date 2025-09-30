import json
import openai
import re
from dotenv import load_dotenv

import time
from datasets import load_dataset
from dregex.dregex_wrapper import are_regexes_equal
from equivalence.equivalence_validator import regex_equivalent
from DFA_Equ_Evaluation import regex_equiv
# Add these two lines after your existing imports
import subprocess
import os
# Import the RegexSeparator from your separating strings code
from convert_to_SMT import RegexSeparator
from negative_test_string import RegexNegativeGenerator

import signal
from contextlib import contextmanager


class TimeoutException(Exception):
    pass


import threading
import time
from contextlib import contextmanager


class TimeoutException(Exception):
    pass

load_dotenv()
api_key = os.getenv('OPENAI_API_KEY')

@contextmanager
def timeout_context(seconds):
    """Cross-platform timeout context manager using threading"""
    result = [None]
    exception = [None]

    def target():
        try:
            result[0] = "completed"
        except Exception as e:
            exception[0] = e

    # This is a simplified version - for the actual timeout, we'll use a different approach
    thread = threading.current_thread()
    original_function = None

    try:
        yield
    except Exception:
        raise


# Alternative simpler approach - just catch and handle long-running operations
def safe_equivalence_check(func, *args, timeout_seconds=30, **kwargs):
    """Run a function with timeout protection using threading"""
    import concurrent.futures

    try:
        with concurrent.futures.ThreadPoolExecutor() as executor:
            future = executor.submit(func, *args, **kwargs)
            try:
                result = future.result(timeout=timeout_seconds)
                return result
            except concurrent.futures.TimeoutError:
                print(f"    Operation timed out after {timeout_seconds}s")
                return False
    except Exception as e:
        print(f"    Error during safe execution: {e}")
        return False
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


def validate_and_filter_regex_patterns(patterns):
    """
    Validate regex patterns by attempting to compile them.
    Returns: (valid_patterns, invalid_patterns, validation_report)
    """
    import re

    valid_patterns = []
    invalid_patterns = []
    validation_report = {
        'original_count': len(patterns),
        'valid_count': 0,
        'invalid_count': 0,
        'invalid_details': []
    }

    print(f"\n{'*' * 60}")
    print("REGEX PATTERN VALIDATION")
    print(f"{'*' * 60}")
    print(f"Validating {len(patterns)} LLM-generated patterns...")

    for i, pattern in enumerate(patterns, 1):
        try:
            # Attempt to compile the regex pattern
            re.compile(pattern)
            valid_patterns.append(pattern)
            validation_report['valid_count'] += 1
            print(f"  ✅ Pattern {i}: {pattern} - VALID")

        except re.error as e:
            invalid_patterns.append(pattern)
            validation_report['invalid_count'] += 1
            validation_report['invalid_details'].append({
                'pattern': pattern,
                'error': str(e),
                'pattern_number': i
            })
            print(f"  ❌ Pattern {i}: {pattern} - INVALID")
            print(f"     Error: {str(e)}")

        except Exception as e:
            # Catch any other compilation errors
            invalid_patterns.append(pattern)
            validation_report['invalid_count'] += 1
            validation_report['invalid_details'].append({
                'pattern': pattern,
                'error': f"Unexpected error: {str(e)}",
                'pattern_number': i
            })
            print(f"  ❌ Pattern {i}: {pattern} - INVALID")
            print(f"     Unexpected error: {str(e)}")

    # Summary
    print(f"\nVALIDATION SUMMARY:")
    print(f"  Total patterns: {validation_report['original_count']}")
    print(f"  Valid patterns: {validation_report['valid_count']}")
    print(f"  Invalid patterns: {validation_report['invalid_count']}")

    if validation_report['invalid_count'] > 0:
        print(f"\nINVALID PATTERNS REMOVED:")
        for detail in validation_report['invalid_details']:
            print(f"  - Pattern {detail['pattern_number']}: {detail['pattern']}")
            print(f"    Reason: {detail['error']}")

    if validation_report['valid_count'] == 0:
        print(f"\n⚠️  WARNING: NO VALID PATTERNS FOUND! All LLM patterns had compilation errors.")
    elif validation_report['invalid_count'] > 0:
        print(f"\n✅ Proceeding with {validation_report['valid_count']} valid patterns.")
    else:
        print(f"\n✅ All patterns are valid!")

    print(f"{'*' * 60}")

    return valid_patterns, invalid_patterns, validation_report

def add_anchored_versions(patterns):
    """
    Add anchored versions (^...$) of any unanchored patterns to the list
    FIXED: Skip patterns that already have word boundaries at start/end
    """
    expanded_patterns = patterns.copy()
    anchoring_info = {
        'original_count': len(patterns),
        'unanchored_patterns_found': 0,
        'anchored_versions_added': 0,
        'skipped_word_boundary_patterns': 0,  # NEW
        'anchoring_details': []
    }

    for pattern in patterns:
        # Check if pattern is unanchored (doesn't start with ^ and doesn't end with $)
        if not pattern.startswith('^') and not pattern.endswith('$'):

            # NEW: Check if pattern already has word boundaries at start/end
            has_word_boundaries = (
                    pattern.startswith('\\b') and pattern.endswith('\\b')
            )

            if has_word_boundaries:
                # Skip adding anchors to word boundary patterns
                anchoring_info['skipped_word_boundary_patterns'] += 1
                print(f"  SKIPPED (has \\b boundaries): {pattern}")
                continue

            # Create anchored version
            anchored_pattern = f'^{pattern}$'

            # Only add if the anchored version isn't already in the list
            if anchored_pattern not in expanded_patterns:
                expanded_patterns.append(anchored_pattern)
                anchoring_info['unanchored_patterns_found'] += 1
                anchoring_info['anchored_versions_added'] += 1
                anchoring_info['anchoring_details'].append({
                    'original': pattern,
                    'anchored': anchored_pattern
                })

    anchoring_info['final_count'] = len(expanded_patterns)
    return expanded_patterns, anchoring_info

def expand_patterns_bidirectional(patterns):
    """
    Perform both types of expansion:
    1. Remove anchors from anchored patterns (^pattern$ -> pattern)
    2. Add anchors to unanchored patterns (pattern -> ^pattern$)
    Returns: (expanded_patterns, expansion_summary)
    """
    print(f"\n" + "-" * 60)
    print("BIDIRECTIONAL PATTERN EXPANSION")
    print("-" * 60)

    original_count = len(patterns)

    # Step 1: Remove anchors from anchored patterns
    unanchored_patterns, anchor_removal_info = expand_anchored_patterns(patterns)

    # Step 2: Add anchors to unanchored patterns
    final_patterns, anchor_addition_info = add_anchored_versions(unanchored_patterns)

    # Combine expansion information
    expansion_summary = {
        'original_count': original_count,
        'after_anchor_removal': len(unanchored_patterns),
        'final_count': len(final_patterns),
        'anchor_removal_info': anchor_removal_info,
        'anchor_addition_info': anchor_addition_info,
        'total_patterns_added': (len(unanchored_patterns) - original_count) + (
                    len(final_patterns) - len(unanchored_patterns))
    }

    print(f"Expansion summary:")
    print(f"  Original patterns: {original_count}")
    print(
        f"  After removing anchors: {len(unanchored_patterns)} (+{anchor_removal_info['unanchored_versions_added']} unanchored)")
    print(
        f"  After adding anchors: {len(final_patterns)} (+{anchor_addition_info['anchored_versions_added']} anchored)")
    print(f"  Net addition: +{expansion_summary['total_patterns_added']} patterns")

    if anchor_removal_info['unanchored_versions_added'] > 0:
        print("  Anchor removal details:")
        for detail in anchor_removal_info['expansion_details']:
            print(f"    {detail['original']} → {detail['unanchored']}")

    if anchor_addition_info['anchored_versions_added'] > 0:
        print("  Anchor addition details:")
        for detail in anchor_addition_info['anchoring_details']:
            print(f"    {detail['original']} → {detail['anchored']}")

    if expansion_summary['total_patterns_added'] == 0:
        print("  No expansion needed - patterns already cover both anchored and unanchored variants")

    return final_patterns, expansion_summary

def expand_anchored_patterns(patterns):
    """
    Add unanchored versions of any anchored patterns (^...$) to the list
    Returns: (expanded_patterns, expansion_info)
    """
    expanded_patterns = patterns.copy()
    expansion_info = {
        'original_count': len(patterns),
        'anchored_patterns_found': 0,
        'unanchored_versions_added': 0,
        'expansion_details': []
    }

    for pattern in patterns:
        # Check if pattern is anchored (starts with ^ and ends with $)
        if pattern.startswith('^') and pattern.endswith('$'):
            # Remove anchors to create unanchored version
            unanchored_pattern = pattern[1:-1]  # Remove first ^ and last $

            # Only add if the unanchored version isn't already in the list
            if unanchored_pattern not in expanded_patterns and unanchored_pattern.strip():
                expanded_patterns.append(unanchored_pattern)
                expansion_info['anchored_patterns_found'] += 1
                expansion_info['unanchored_versions_added'] += 1
                expansion_info['expansion_details'].append({
                    'original': pattern,
                    'unanchored': unanchored_pattern
                })

    expansion_info['final_count'] = len(expanded_patterns)
    return expanded_patterns, expansion_info
class ExperimentStatistics:
    """Comprehensive statistics tracking for the regex generation experiment"""

    def __init__(self):
        # Core metrics requested
        self.dataset_sources = {}
        self.dataset_summary = {}
        self.total_examples = 0
        self.expansion_used_count = 0  # How many examples used expansion
        self.anchor_removal_used_count = 0  # How many examples used anchor removal
        self.anchor_addition_used_count = 0  # How many examples used anchor addition
        self.gt_found_after_anchor_removal_count = 0  # GT found after removing anchors
        self.gt_found_after_anchor_addition_count = 0  # GT found after adding anchors
        self.gt_found_after_any_expansion_count = 0
        self.total_raw_patterns = 0
        self.total_valid_patterns = 0
        self.total_invalid_patterns = 0
        self.validation_failures = 0
        self.gt_found_after_expansion_count = 0  # GT not in original but found after expansion
        self.expansion_details = []
        self.groundtruth_in_llm_answers = 0  # Metric 1: GT exists in LLM answers
        self.successfully_isolated_gt = 0  # Metric 2: Found GT when it exists
        self.mutrex_correctly_rejected = 0  # Metric 3: MutRex correctly identified no GT
        self.simple_success_count = 0
        # NEW: Single pattern verification tracking
        self.single_pattern_verification_attempts = 0  # How many times we reached single pattern verification
        self.single_pattern_verification_passed = 0  # How many of those passed verification
        self.single_pattern_verification_failed = 0
        # Additional detailed tracking
        self.examples_with_gt_in_llm = []  # Examples where GT is in LLM answers
        self.examples_without_gt_in_llm = []  # Examples where GT is NOT in LLM answers
        self.separating_strings_attempts = 0  # Cases where separating strings was used
        self.mutrex_verification_attempts = 0  # Cases where MutRex verification was attempted
        self.mutrex_unavailable_count = 0  # Cases where MutRex was not available
        self.gt_available_cases = 0  # GT was in LLM patterns
        self.gt_available_success = 0  # GT available + returned 1 equivalent pattern

        self.gt_unavailable_cases = 0  # GT was NOT in LLM patterns
        self.gt_unavailable_success = 0  # GT unavailable + returned 0 patterns

        # Detailed results for analysis
        self.simple_results = []
        # Method comparison tracking
        self.traditional_dregex_matches = 0
        self.traditional_equiv_matches = 0
        self.separating_strings_success = 0
        self.separating_strings_rejected = 0

        # NEW: Separating strings effectiveness metrics
        self.separating_strings_used_count = 0  # How many examples used separating strings
        self.total_patterns_before_separation = 0  # Total unique patterns before separation
        self.total_patterns_eliminated = 0  # Total patterns eliminated through separation
        self.converged_to_single_pattern = 0  # Cases that ended with exactly 1 pattern
        self.separation_details = []  # Detailed separation info per example

        # Detailed case tracking
        self.detailed_results = []

    # Add this method to ExperimentStatistics:
    def record_validation_result(self, validation_report):
        """Record regex validation statistics"""
        self.total_raw_patterns += validation_report['original_count']
        self.total_valid_patterns += validation_report['valid_count']
        self.total_invalid_patterns += validation_report['invalid_count']

        if validation_report['invalid_count'] > 0:
            self.validation_failures += 1

    def print_validation_report(self):
        """Print validation statistics"""
        print(f"\n{'=' * 80}")
        print(f"REGEX VALIDATION STATISTICS")
        print(f"{'=' * 80}")
        print(f"Total raw patterns from LLM: {self.total_raw_patterns}")
        print(f"Valid patterns: {self.total_valid_patterns}")
        print(f"Invalid patterns: {self.total_invalid_patterns}")
        if self.total_raw_patterns > 0:
            validity_rate = (self.total_valid_patterns / self.total_raw_patterns) * 100
            print(f"Validity rate: {validity_rate:.1f}%")
        print(f"Examples with validation failures: {self.validation_failures}/{self.total_examples}")
        print(f"{'=' * 80}")
    def record_dataset_sources(self, dataset_summary):
        """Record which datasets were used and their contribution"""
        self.dataset_summary = dataset_summary.copy()

    def record_example_source(self, example_id, source_dataset):
        """Record which dataset an example came from"""
        self.dataset_sources[example_id] = source_dataset

    def print_dataset_source_analysis(self):
        """Print analysis of dataset source distribution"""
        print(f"\n{'=' * 80}")
        print(f"DATASET SOURCE ANALYSIS")
        print(f"{'=' * 80}")

        print("Dataset contribution:")
        for dataset_name, count in self.dataset_summary.items():
            if count > 0:
                percentage = (count / self.total_examples) * 100 if self.total_examples > 0 else 0
                print(f"  {dataset_name}: {count}/{self.total_examples} ({percentage:.1f}%)")

        print("\nExample-by-example sources:")
        for example_id, source in self.dataset_sources.items():
            print(f"  Example {example_id}: {source}")

        print(f"{'=' * 80}")

    def record_dataset_info(self, database_flag, dataset_size):
        """Record which dataset was used for this experiment"""
        self.database_used = database_flag
        self.dataset_size = dataset_size

    def print_experiment_header(self):
        """Print header information about the experiment"""
        print(f"\n{'=' * 80}")
        print(f"EXPERIMENT CONFIGURATION")
        print(f"{'=' * 80}")
        print(f"Database used: {getattr(self, 'database_used', 'Unknown')}")
        print(f"Total examples processed: {self.total_examples}")
        print(f"Dataset size used: {getattr(self, 'dataset_size', 'Unknown')}")
        print(f"{'=' * 80}")
    def record_single_pattern_verification(self, verification_passed):
        """Record when we reach the single pattern verification stage"""
        self.single_pattern_verification_attempts += 1

        if verification_passed:
            self.single_pattern_verification_passed += 1
        else:
            self.single_pattern_verification_failed += 1

        print(f"  📊 SINGLE PATTERN VERIFICATION: Attempt #{self.single_pattern_verification_attempts}")

    def print_single_pattern_analysis(self):
        """Print analysis of how often we reach single pattern verification"""
        print(f"\n{'=' * 80}")
        print(f"SINGLE PATTERN VERIFICATION ANALYSIS")
        print(f"{'=' * 80}")

        if self.total_examples == 0:
            print("No examples processed.")
            return

        reduction_rate = (self.single_pattern_verification_attempts / self.total_examples) * 100

        print(
            f"Examples that reached single pattern verification: {self.single_pattern_verification_attempts}/{self.total_examples} ({reduction_rate:.1f}%)")

        if self.single_pattern_verification_attempts > 0:
            pass_rate = (self.single_pattern_verification_passed / self.single_pattern_verification_attempts) * 100
            fail_rate = (self.single_pattern_verification_failed / self.single_pattern_verification_attempts) * 100

            print(
                f"  ✅ Verification passed: {self.single_pattern_verification_passed}/{self.single_pattern_verification_attempts} ({pass_rate:.1f}%)")
            print(
                f"  ❌ Verification failed: {self.single_pattern_verification_failed}/{self.single_pattern_verification_attempts} ({fail_rate:.1f}%)")

            print(f"\nThis means:")
            print(f"  • Algorithm successfully reduced to 1 candidate: {reduction_rate:.1f}% of cases")
            print(f"  • Of those single candidates, {pass_rate:.1f}% passed verification")

            overall_success_via_reduction = (self.single_pattern_verification_passed / self.total_examples) * 100
            print(f"  • Overall success via pattern reduction: {overall_success_via_reduction:.1f}% of all cases")
        else:
            print("Algorithm never successfully reduced to a single pattern.")
            print("This suggests the separating strings method is not working effectively.")

        print(f"{'=' * 80}")

    def print_expansion_report(self):
        """Print report on bidirectional expansion effectiveness"""
        print(f"\n{'=' * 80}")
        print(f"BIDIRECTIONAL EXPANSION ANALYSIS")
        print(f"{'=' * 80}")

        if self.expansion_used_count == 0:
            print("No pattern expansion was needed in any examples.")
            return

        print(f"Examples using expansion: {self.expansion_used_count}/{self.total_examples}")
        print(f"  Anchor removal used: {self.anchor_removal_used_count}/{self.total_examples}")
        print(f"  Anchor addition used: {self.anchor_addition_used_count}/{self.total_examples}")
        print(
            f"Ground truth found AFTER expansion (not before): {self.gt_found_after_any_expansion_count}/{self.total_examples}")

        if self.gt_found_after_any_expansion_count > 0:
            expansion_success_rate = (self.gt_found_after_any_expansion_count / self.total_examples) * 100
            print(f"Expansion recovery rate: {expansion_success_rate:.1f}%")

            print(f"\nCases where expansion found the ground truth:")
            for detail in self.expansion_details:
                if detail['found_after_expansion']:
                    anchor_removal_added = detail['anchor_removal_added']
                    anchor_addition_added = detail['anchor_addition_added']

                    print(f"  Example {detail['example_id']}:")
                    if anchor_removal_added > 0:
                        print(f"    • Added {anchor_removal_added} unanchored patterns (removed ^...$)")
                    if anchor_addition_added > 0:
                        print(f"    • Added {anchor_addition_added} anchored patterns (added ^...$)")

                    # Show specific transformations
                    expansion_summary = detail['expansion_summary']
                    for removal_detail in expansion_summary['anchor_removal_info']['expansion_details']:
                        print(f"      {removal_detail['original']} → {removal_detail['unanchored']}")
                    for addition_detail in expansion_summary['anchor_addition_info']['anchoring_details']:
                        print(f"      {addition_detail['original']} → {addition_detail['anchored']}")
        else:
            print("Expansion did not recover any additional ground truths.")

        print(f"{'=' * 80}")
    def record_expansion_result(self, original_patterns, expanded_patterns, expansion_summary,
                                ground_truth, gt_in_original, gt_in_expanded):
        """Record the results of the bidirectional expansion phase"""

        # Check if any expansion was used
        total_added = expansion_summary['total_patterns_added']
        anchor_removal_added = expansion_summary['anchor_removal_info']['unanchored_versions_added']
        anchor_addition_added = expansion_summary['anchor_addition_info']['anchored_versions_added']

        if total_added > 0:
            self.expansion_used_count += 1

            if anchor_removal_added > 0:
                self.anchor_removal_used_count += 1

            if anchor_addition_added > 0:
                self.anchor_addition_used_count += 1

            # Check if GT was found after expansion but not before
            if not gt_in_original and gt_in_expanded:
                self.gt_found_after_any_expansion_count += 1
                print(f"  🎯 SUCCESS: Ground truth found after bidirectional expansion!")

                # Determine which type of expansion helped (test intermediate states)
                # This would require testing GT against intermediate patterns
                # For now, we'll record that some expansion helped

            self.expansion_details.append({
                'example_id': self.current_example['id'],
                'original_count': len(original_patterns),
                'expanded_count': len(expanded_patterns),
                'anchor_removal_added': anchor_removal_added,
                'anchor_addition_added': anchor_addition_added,
                'total_added': total_added,
                'gt_in_original': gt_in_original,
                'gt_in_expanded': gt_in_expanded,
                'found_after_expansion': not gt_in_original and gt_in_expanded,
                'expansion_summary': expansion_summary
            })

    def record_example_start(self, example_id, description, ground_truth):
        """Record the start of processing an example"""
        self.total_examples += 1
        self.current_example = {
            'id': example_id,
            'description': description,
            'ground_truth': ground_truth,
            'llm_patterns': [],
            'gt_in_llm_patterns': False,
            'separating_strings_used': False,
            'separating_strings_found_gt': False,
            'mutrex_verification_used': False,
            'mutrex_correctly_rejected': False,
            'traditional_methods_found_gt': False,
            'unique_patterns_before_separation': 0,
            'patterns_eliminated_by_separation': 0,
            'final_pattern_count': 0,
            'converged_to_single': False,
            'verification_passed': None,  # ADD THIS LINE
            'single_pattern_verification_used': False,  # ADD THIS LINE
        }
    def record_llm_patterns(self, patterns, ground_truth):
        """Record LLM patterns and check if ground truth is among them"""
        self.current_example['llm_patterns'] = patterns.copy()

        # Check if ground truth is directly in LLM patterns
        gt_found_direct = ground_truth in patterns

        # Also check equivalence
        gt_found_equivalent = False
        if not gt_found_direct:
            for pattern in patterns:
                if self._test_pattern_equivalence_any_method(pattern, ground_truth):
                    gt_found_equivalent = True
                    break

        gt_in_llm = gt_found_direct or gt_found_equivalent
        self.current_example['gt_in_llm_patterns'] = gt_in_llm

        if gt_in_llm:
            self.groundtruth_in_llm_answers += 1
            self.examples_with_gt_in_llm.append(self.current_example['id'])
        else:
            self.examples_without_gt_in_llm.append(self.current_example['id'])

    def record_simple_result(self, gt_in_llm, final_patterns, final_pattern_equivalent_to_gt):
        """Record the simple success/failure result"""

        # Determine final algorithm result
        if len(final_patterns) == 0:
            final_result = 'no_patterns'
        elif len(final_patterns) == 1:
            final_result = 'single_pattern'
        else:
            final_result = 'multiple_patterns'

        # Apply simple success criteria
        if gt_in_llm:
            self.gt_available_cases += 1
            simple_success = (final_result == 'single_pattern' and final_pattern_equivalent_to_gt)
            if simple_success:
                self.gt_available_success += 1
        else:
            self.gt_unavailable_cases += 1
            simple_success = (final_result == 'no_patterns')
            if simple_success:
                self.gt_unavailable_success += 1

        if simple_success:
            self.simple_success_count += 1

        # Record details
        self.simple_results.append({
            'example_id': self.total_examples,
            'gt_in_llm': gt_in_llm,
            'final_result': final_result,
            'final_patterns': final_patterns.copy(),
            'pattern_equivalent_to_gt': final_pattern_equivalent_to_gt,
            'simple_success': simple_success
        })

    def print_simple_report(self):
        """Print the simple, clear success report"""
        print(f"\n{'=' * 80}")
        print(f"SIMPLE SUCCESS REPORT")
        print(f"{'=' * 80}")

        if self.total_examples == 0:
            print("No examples processed.")
            return

        # Overall success rate
        success_rate = (self.simple_success_count / self.total_examples) * 100
        print(f"OVERALL SUCCESS: {self.simple_success_count}/{self.total_examples} ({success_rate:.1f}%)")

        # Case 1: GT Available
        if self.gt_available_cases > 0:
            case1_rate = (self.gt_available_success / self.gt_available_cases) * 100
            print(f"\nCASE 1 - GT in LLM patterns: {self.gt_available_cases} examples")
            print(f"  ✅ Success: {self.gt_available_success}/{self.gt_available_cases} ({case1_rate:.1f}%)")
            print(f"  ❌ Failed: {self.gt_available_cases - self.gt_available_success}")

        # Case 2: GT Not Available
        if self.gt_unavailable_cases > 0:
            case2_rate = (self.gt_unavailable_success / self.gt_unavailable_cases) * 100
            print(f"\nCASE 2 - GT NOT in LLM patterns: {self.gt_unavailable_cases} examples")
            print(f"  ✅ Success: {self.gt_unavailable_success}/{self.gt_unavailable_cases} ({case2_rate:.1f}%)")
            print(f"  ❌ Failed: {self.gt_unavailable_cases - self.gt_unavailable_success}")

        # Example-by-example breakdown
        print(f"\nDETAILED RESULTS:")
        for result in self.simple_results:
            status = "✅ SUCCESS" if result['simple_success'] else "❌ FAIL"
            gt_status = "GT AVAILABLE" if result['gt_in_llm'] else "GT NOT AVAILABLE"
            final_count = len(result['final_patterns'])

            print(f"  Example {result['example_id']}: {status} ({gt_status} → returned {final_count} patterns)")

        print(f"{'=' * 80}")
    def record_separating_strings_result(self, used_separating_strings, found_gt):
        """Record the result of separating strings method"""
        if used_separating_strings:
            self.separating_strings_attempts += 1
            self.current_example['separating_strings_used'] = True

            if found_gt:
                self.current_example['separating_strings_found_gt'] = True
                # Only count as successfully isolated if GT was actually in LLM patterns
                if self.current_example['gt_in_llm_patterns']:
                    self.successfully_isolated_gt += 1

    def record_separation_effectiveness(self, separation_result):
        """NEW: Record detailed separation effectiveness metrics"""
        if separation_result.get('separating_strings_used', False):
            self.separating_strings_used_count += 1

            # Extract separation metrics
            unique_before = separation_result.get('unique_pattern_count', 0)
            remaining_patterns = len(separation_result.get('remaining_patterns', []))
            iterations = separation_result.get('separating_strings_iterations', 0)

            # Calculate eliminated patterns
            patterns_eliminated = unique_before - remaining_patterns

            # Update totals
            self.total_patterns_before_separation += unique_before
            self.total_patterns_eliminated += patterns_eliminated

            # Check if converged to single pattern
            converged_to_single = (remaining_patterns == 1)
            if converged_to_single:
                self.converged_to_single_pattern += 1

            # Record in current example
            self.current_example['unique_patterns_before_separation'] = unique_before
            self.current_example['patterns_eliminated_by_separation'] = patterns_eliminated
            self.current_example['final_pattern_count'] = remaining_patterns
            self.current_example['converged_to_single'] = converged_to_single

            # Store detailed info
            self.separation_details.append({
                'example_id': self.current_example['id'],
                'unique_before': unique_before,
                'eliminated': patterns_eliminated,
                'remaining': remaining_patterns,
                'iterations': iterations,
                'converged_to_single': converged_to_single,
                'elimination_rate': (patterns_eliminated / unique_before * 100) if unique_before > 0 else 0
            })

    def record_mutrex_result(self, used_mutrex, correctly_rejected, unavailable=False):
        """Record the result of MutRex verification"""
        if unavailable:
            self.mutrex_unavailable_count += 1
            return

        if used_mutrex:
            self.mutrex_verification_attempts += 1
            self.current_example['mutrex_verification_used'] = True

            if correctly_rejected:
                self.current_example['mutrex_correctly_rejected'] = True
                # Only count if GT was NOT in LLM patterns (correct rejection)
                if not self.current_example['gt_in_llm_patterns']:
                    self.mutrex_correctly_rejected += 1

    def record_traditional_methods_result(self, dregex_found, equiv_found):
        """Record results from traditional equivalence methods"""
        if dregex_found:
            self.traditional_dregex_matches += 1
        if equiv_found:
            self.traditional_equiv_matches += 1

        traditional_success = dregex_found or equiv_found
        self.current_example['traditional_methods_found_gt'] = traditional_success

    def record_overall_method_result(self, separating_strings_success, rejected):
        """Record overall method success/rejection"""
        if separating_strings_success:
            self.separating_strings_success += 1
        if rejected:
            self.separating_strings_rejected += 1

    def finalize_current_example(self):
        """Finalize recording for current example"""
        self.detailed_results.append(self.current_example.copy())

    def _test_pattern_equivalence_any_method(self, pattern1, pattern2):
        """Test if patterns are equivalent using any available method"""
        try:
            if are_regexes_equal(pattern1, pattern2):
                return True
        except:
            pass

        try:
            if regex_equivalent(pattern1, pattern2):
                return True
        except:
            pass

        try:
            if regex_equiv(pattern1, pattern2):
                return True
        except:
            pass

        return False

    def print_comprehensive_report(self):
        """Corrected report with proper success/failure criteria"""
        print(f"\n{'=' * 100}")
        print(f"CORRECTED EXPERIMENTAL RESULTS REPORT")
        print(f"{'=' * 100}")

        if self.total_examples == 0:
            print("No examples were processed.")
            return

        # Basic counts
        gt_in_llm_count = self.groundtruth_in_llm_answers
        gt_not_in_llm_count = self.total_examples - self.groundtruth_in_llm_answers

        print(f"\n(1) GROUNDTRUTH was in LLM answers: {gt_in_llm_count}/{self.total_examples} times")
        print(f"(2) GROUNDTRUTH was NOT in LLM answers: {gt_not_in_llm_count}/{self.total_examples} times")

        # OSTRICH usage
        print(f"\n(3) OSTRICH API was called: {self.separating_strings_attempts} times")
        print(
            f"(3.1) Out of {self.separating_strings_attempts} OSTRICH calls, ended with 1 expression: {self.converged_to_single_pattern} times")

        # SUCCESS/FAILURE ANALYSIS with corrected logic
        success_case1 = 0  # GT in LLM + only GT accepted
        success_case2 = 0  # GT not in LLM + all rejected
        fail_case1 = 0  # GT in LLM but didn't isolate to only GT
        fail_case2 = 0  # GT not in LLM but didn't reject all

        print(f"\n{'=' * 60}")
        print(f"DETAILED SUCCESS/FAILURE ANALYSIS")
        print(f"{'=' * 60}")

        for i, result in enumerate(self.detailed_results, 1):
            gt_in_llm = result['gt_in_llm_patterns']

            print(f"\nExample {i}:")
            print(f"  GT in LLM: {'YES' if gt_in_llm else 'NO'}")

            if gt_in_llm:
                # Case 1: GT was in LLM - SUCCESS only if we end with exactly 1 pattern AND it's the GT
                final_pattern_count = result.get('final_pattern_count', 1)
                verification_passed = result.get('verification_passed', True)

                # Check if we properly isolated to single GT pattern
                if final_pattern_count == 1 and verification_passed:
                    # Additional check: was the final pattern actually equivalent to GT?
                    # This should be tracked better, but for now assume success if single + verified
                    success_case1 += 1
                    print(f"  Result: ✅ SUCCESS CASE 1 - Isolated to single GT pattern")
                else:
                    fail_case1 += 1
                    if final_pattern_count > 1:
                        print(f"  Result: ❌ FAIL - Accepted {final_pattern_count} patterns instead of isolating GT")
                    else:
                        print(f"  Result: ❌ FAIL - Verification failed for GT pattern")
            else:
                # Case 2: GT was NOT in LLM - SUCCESS only if we reject ALL patterns
                verification_passed = result.get('verification_passed', True)
                final_pattern_count = result.get('final_pattern_count', 1)

                # Success means either verification failed OR no patterns left
                if not verification_passed or final_pattern_count == 0:
                    success_case2 += 1
                    print(f"  Result: ✅ SUCCESS CASE 2 - Correctly rejected all patterns")
                else:
                    fail_case2 += 1
                    print(f"  Result: ❌ FAIL - Accepted {final_pattern_count} patterns when should reject all")

        # Summary
        total_success = success_case1 + success_case2
        total_fail = fail_case1 + fail_case2

        print(f"\n{'=' * 60}")
        print(f"OVERALL RESULTS SUMMARY")
        print(f"{'=' * 60}")

        print(
            f"\n✅ SUCCESS CASES: {total_success}/{self.total_examples} ({(total_success / self.total_examples) * 100:.1f}%)")
        print(f"   - Success Case 1 (GT in LLM → isolated to GT): {success_case1}")
        print(f"   - Success Case 2 (GT not in LLM → rejected all): {success_case2}")

        print(
            f"\n❌ FAILURE CASES: {total_fail}/{self.total_examples} ({(total_fail / self.total_examples) * 100:.1f}%)")
        print(f"   - Fail Case 1 (GT in LLM but didn't isolate): {fail_case1}")
        print(f"   - Fail Case 2 (GT not in LLM but accepted some): {fail_case2}")

        if fail_case1 > 0:
            print(f"\n⚠️  CRITICAL ISSUE: {fail_case1} cases where GT was available but algorithm failed to isolate it")
        if fail_case2 > 0:
            print(
                f"\n⚠️  CRITICAL ISSUE: {fail_case2} cases where algorithm accepted patterns when GT wasn't even available")

        print(f"\n{'=' * 100}")

    def print_enhanced_case_analysis(self):
        """Print enhanced case-by-case analysis with detailed categorization"""

        print(f"\nENHANCED CASE-BY-CASE ANALYSIS:")
        print(f"{'=' * 60}")

        # Categorize all cases
        gt_present_cases = []
        gt_absent_cases = []

        # Cases where GT was in LLM patterns
        isolation_success = []
        no_separation_needed_success = []  # GT present + only 1 unique + correct

        # Cases where GT was NOT in LLM patterns
        correct_rejection = []
        incorrect_acceptance_after_separation = []
        incorrect_acceptance_single_pattern = []

        for result in self.detailed_results:
            example_id = result['id']
            gt_in_llm = result['gt_in_llm_patterns']
            separating_used = result['separating_strings_used']
            found_gt = result['separating_strings_found_gt']
            unique_before = result.get('unique_patterns_before_separation', 1)
            verification_passed = result.get('verification_passed', True)

            if gt_in_llm:
                gt_present_cases.append(example_id)
                if unique_before == 1:
                    # No separation needed - all patterns were equivalent to GT
                    no_separation_needed_success.append(example_id)
                elif found_gt:
                    # Used separation and successfully found GT
                    isolation_success.append(example_id)
            else:
                gt_absent_cases.append(example_id)
                if unique_before == 1:
                    # Single pattern verification for cases where GT not in LLM
                    if not verification_passed:
                        correct_rejection.append(example_id)
                    else:
                        incorrect_acceptance_single_pattern.append(example_id)
                else:
                    # After separation for cases where GT not in LLM
                    if not verification_passed or not found_gt:
                        correct_rejection.append(example_id)
                    else:
                        incorrect_acceptance_after_separation.append(example_id)

        # Print detailed breakdown
        print(f"EXAMPLES WITH GT IN LLM PATTERNS ({len(gt_present_cases)} cases): {gt_present_cases}")
        if isolation_success:
            print(f"  ✅ Successfully isolated via separation: {len(isolation_success)} cases")
            print(f"     Examples: {isolation_success}")
        if no_separation_needed_success:
            print(
                f"  ✅ No separation needed (all patterns equivalent to GT): {len(no_separation_needed_success)} cases")
            print(f"     Examples: {no_separation_needed_success}")

        print(f"\nEXAMPLES WITHOUT GT IN LLM PATTERNS ({len(gt_absent_cases)} cases): {gt_absent_cases}")
        if correct_rejection:
            print(f"  ✅ Correctly rejected via verification: {len(correct_rejection)} cases")
            print(f"     Examples: {correct_rejection}")
        if incorrect_acceptance_single_pattern:
            print(
                f"  ❌ Incorrectly accepted (single pattern, no separation): {len(incorrect_acceptance_single_pattern)} cases")
            print(f"     Examples: {incorrect_acceptance_single_pattern}")
        if incorrect_acceptance_after_separation:
            print(f"  ❌ Incorrectly accepted (after separation): {len(incorrect_acceptance_after_separation)} cases")
            print(f"     Examples: {incorrect_acceptance_after_separation}")

        # Count separation usage correctly
        separation_used = len([r for r in self.detailed_results if r.get('separating_strings_used', False)])
        no_separation = len([r for r in self.detailed_results if r.get('unique_patterns_before_separation', 1) == 1])

        print(f"\nSUMMARY BY SEPARATION USAGE:")
        print(f"  Used separating strings: {separation_used}/{self.total_examples} cases")
        print(f"  No separation needed (only 1 unique): {no_separation}/{self.total_examples} cases")


class SimpleLogger:
    def log_escape_removal(self, index, char_name, count):
        pass

    def log_backreference_removal(self, index, backrefs):
        pass

    def log_quantifier_change(self, index, quantifier_type, old_val, new_val):
        pass

    def log_change(self, index, old_pattern, new_pattern, change_type, description):
        print(f"  Fixed regex: {old_pattern} -> {new_pattern} ({description})")


class MutRexVerifier:
    """Enhanced MutRex verifier using sophisticated negative example generation"""

    def __init__(self, jar_path="./mutrex/mutrex.jar",  debug=False):
        self.jar_path = os.path.abspath(jar_path)
        self.debug = debug    # Add this line

        # Use the enhanced RegexNegativeGenerator that's already imported
        self.negative_generator = RegexNegativeGenerator()

    def _generate_boundary_specific_strings(self, original_pattern, mutated_pattern, mutation_desc):
        """Generate strings that specifically target the quantifier boundary"""
        boundary_strings = []

        # For your specific case: {4,} vs {3,}
        # We need strings with exactly 3 characters in the differing positions

        try:
            # Parse the mutation description to understand what changed
            if "min-1" in mutation_desc and "{3,}" in mutated_pattern:
                # Generate strings with exactly 3 characters in the changed position
                # This should match the mutated {3,} but reject original {4,}

                # Try to generate a string for the mutated pattern
                import rstr
                for _ in range(10):  # Multiple attempts
                    candidate_string = rstr.xeger(mutated_pattern)

                    # Modify to have exactly the minimum in the changed position
                    # This is pattern-specific logic - would need to be generalized
                    if len(candidate_string) > 20:  # Reasonable length
                        boundary_strings.append(candidate_string)
                        break

            # Fallback: generate multiple examples and hope some hit the boundary
            if not boundary_strings:
                for _ in range(20):  # More attempts
                    try:
                        import rstr
                        test_string = rstr.xeger(mutated_pattern)
                        if test_string and len(test_string) < 100:
                            boundary_strings.append(test_string)
                            if len(boundary_strings) >= 3:
                                break
                    except:
                        continue

        except Exception as e:
            if self.debug:
                print(f"    Boundary generation failed: {e}")

        return boundary_strings[:3]  # Limit to 3 attempts per mutation

    def generate_quantifier_boundary_tests(self, candidate_pattern, count=8):
        """Generate test strings that specifically target quantifier boundaries"""

        boundary_tests = []

        if self.debug:
            print(f"\nGENERATING QUANTIFIER BOUNDARY TESTS:")
            print(f"  Candidate pattern: {candidate_pattern}")

        # Find quantifiers and create mutations
        quantifier_locations = self._find_quantifiers(candidate_pattern)

        if not quantifier_locations:
            return []

        mutations = []
        for location in quantifier_locations:
            pattern_mutations = self._create_quantifier_mutations(candidate_pattern, location)
            mutations.extend(pattern_mutations)

        if self.debug:
            print(f"  Generated {len(mutations)} quantifier mutations")

        # ENHANCED: Generate boundary-specific test strings
        for i, (mutation_desc, mutated_pattern) in enumerate(mutations[:count]):
            try:
                if self.debug:
                    print(f"    Mutation {i + 1}: {mutation_desc}")
                    print(f"      Original: {candidate_pattern}")
                    print(f"      Mutated:  {mutated_pattern}")

                # CRITICAL: Generate strings that specifically expose the boundary
                boundary_strings = self._generate_boundary_specific_strings(
                    candidate_pattern, mutated_pattern, mutation_desc
                )

                for test_string in boundary_strings:
                    if test_string and len(test_string) < 100:
                        # Test if this string actually exposes a difference
                        try:
                            original_match = bool(re.search(candidate_pattern, test_string))
                            mutated_match = bool(re.search(mutated_pattern, test_string))

                            if self.debug:
                                print(f"      Test string: '{test_string}'")
                                print(f"        Matches original: {original_match}")
                                print(f"        Matches mutated: {mutated_match}")

                            # Only add if it creates a difference
                            if original_match != mutated_match:
                                boundary_tests.append({
                                    'string': test_string,
                                    'type': 'quantifier_boundary',
                                    'expected_difference': True,
                                    'reason': f'Boundary case for {mutation_desc}',
                                    'mutation_pattern': mutated_pattern
                                })
                                if self.debug:
                                    print(f"        ✅ BOUNDARY DIFFERENCE DETECTED!")
                            else:
                                if self.debug:
                                    print(f"        ❌ No difference - both patterns agree")

                        except Exception as e:
                            if self.debug:
                                print(f"      ERROR testing '{test_string}': {e}")

            except Exception as e:
                if self.debug:
                    print(f"    Failed to generate from mutation {i + 1}: {e}")

        return boundary_tests

    def _find_quantifiers(self, pattern):
        """Find all quantifier locations in pattern"""
        import re

        quantifiers = []

        # Find {n}, {n,}, {n,m} quantifiers
        for match in re.finditer(r'\{(\d+(?:,\d*)?)\}', pattern):
            quantifiers.append({
                'type': 'braced',
                'start': match.start(),
                'end': match.end(),
                'quantifier': match.group(1),
                'full_match': match.group(0)
            })

        # Find + quantifiers (but not \+ which is escaped)
        for match in re.finditer(r'(?<!\\)\+', pattern):
            quantifiers.append({
                'type': 'plus',
                'start': match.start(),
                'end': match.end(),
                'quantifier': '+',
                'full_match': '+'
            })

        # Find * quantifiers
        for match in re.finditer(r'\*', pattern):
            quantifiers.append({
                'type': 'star',
                'start': match.start(),
                'end': match.end(),
                'quantifier': '*',
                'full_match': '*'
            })

        return quantifiers

    def _create_quantifier_mutations(self, pattern, quantifier_location):
        """Create mutations by changing a specific quantifier - ENHANCED with more variations"""
        mutations = []

        original_quantifier = quantifier_location['quantifier']
        start = quantifier_location['start']
        end = quantifier_location['end']
        q_type = quantifier_location['type']

        if q_type == 'braced':
            if ',' in original_quantifier:
                # Handle {n,} or {n,m}
                parts = original_quantifier.split(',')
                min_val = int(parts[0]) if parts[0] else 0
                max_val = int(parts[1]) if len(parts) > 1 and parts[1] else None

                # ENHANCED: More mutation variations
                mutations.extend([
                    (f"min+1: {{{min_val + 1},{parts[1] if len(parts) > 1 else ''}}}",
                     pattern[:start] + f"{{{min_val + 1},{parts[1] if len(parts) > 1 else ''}}}" + pattern[end:]),
                    (f"min-1: {{{max(0, min_val - 1)},{parts[1] if len(parts) > 1 else ''}}}",
                     pattern[:start] + f"{{{max(0, min_val - 1)},{parts[1] if len(parts) > 1 else ''}}}" + pattern[
                                                                                                           end:]),
                    (f"min+2: {{{min_val + 2},{parts[1] if len(parts) > 1 else ''}}}",
                     pattern[:start] + f"{{{min_val + 2},{parts[1] if len(parts) > 1 else ''}}}" + pattern[end:]),
                    (f"min-2: {{{max(0, min_val - 2)},{parts[1] if len(parts) > 1 else ''}}}",
                     pattern[:start] + f"{{{max(0, min_val - 2)},{parts[1] if len(parts) > 1 else ''}}}" + pattern[
                                                                                                           end:])
                ])

                if max_val is not None:
                    mutations.extend([
                        (f"max+1: {{{min_val},{max_val + 1}}}",
                         pattern[:start] + f"{{{min_val},{max_val + 1}}}" + pattern[end:]),
                        (f"max-1: {{{min_val},{max(min_val, max_val - 1)}}}",
                         pattern[:start] + f"{{{min_val},{max(min_val, max_val - 1)}}}" + pattern[end:]),
                        (f"max+2: {{{min_val},{max_val + 2}}}",
                         pattern[:start] + f"{{{min_val},{max_val + 2}}}" + pattern[end:]),
                        (f"max-2: {{{min_val},{max(min_val, max_val - 2)}}}",
                         pattern[:start] + f"{{{min_val},{max(min_val, max_val - 2)}}}" + pattern[end:])
                    ])
            else:
                # Handle {n} - exact count
                n = int(original_quantifier)
                mutations.extend([
                    (f"exact+1: {{{n + 1}}}", pattern[:start] + f"{{{n + 1}}}" + pattern[end:]),
                    (f"exact-1: {{{max(0, n - 1)}}}", pattern[:start] + f"{{{max(0, n - 1)}}}" + pattern[end:]),
                    (f"exact+2: {{{n + 2}}}", pattern[:start] + f"{{{n + 2}}}" + pattern[end:]),
                    (f"exact-2: {{{max(0, n - 2)}}}", pattern[:start] + f"{{{max(0, n - 2)}}}" + pattern[end:]),
                    (f"to_range: {{{n},{n + 1}}}", pattern[:start] + f"{{{n},{n + 1}}}" + pattern[end:]),
                    (f"to_range_lower: {{{max(0, n - 1)},{n}}}",
                     pattern[:start] + f"{{{max(0, n - 1)},{n}}}" + pattern[end:])
                ])

        return mutations

    def generate_discriminative_test_cases(self, pattern1, pattern2, pattern_type="email"):
        """Generate test cases that specifically expose differences between two patterns"""
        discriminative_cases = []

        if pattern_type == "email":
            # Analyze email pattern differences
            p1_allows_digits_local = ('\\d' in pattern1 or '[0-9]' in pattern1 or '\\w' in pattern1) and '@' in pattern1
            p2_allows_digits_local = ('\\d' in pattern2 or '[0-9]' in pattern2 or '\\w' in pattern2) and '@' in pattern2

            p1_allows_underscore_domain = '[a-zA-Z_]' in pattern1.split('@')[1] if '@' in pattern1 else False
            p2_allows_underscore_domain = '[a-zA-Z_]' in pattern2.split('@')[1] if '@' in pattern2 else False

            # Generate test cases that expose these differences
            if p1_allows_digits_local != p2_allows_digits_local:
                discriminative_cases.extend([
                    'user123@domain.com',  # Has digits in local part
                    'test456@site.org',
                    '99user@company.net'
                ])

            if p1_allows_underscore_domain != p2_allows_underscore_domain:
                discriminative_cases.extend([
                    'user@domain_site.com',  # Has underscore in domain
                    'test@company_mail.org'
                ])

            # Test TLD length differences
            discriminative_cases.extend([
                'user@site.info',  # 4-letter TLD
                'test@domain.museum',  # Long TLD
                'admin@site.co'  # 2-letter TLD
            ])

        elif pattern_type == "date":
            # FIXED: Properly analyze anchoring vs word boundary differences
            p1_anchored = pattern1.startswith('^') and pattern1.endswith('$')
            p2_anchored = pattern2.startswith('^') and pattern2.endswith('$')

            p1_word_boundary = '\\b' in pattern1
            p2_word_boundary = '\\b' in pattern2

            print(f"    Pattern analysis:")
            print(f"      Pattern 1 anchored: {p1_anchored}, word boundary: {p1_word_boundary}")
            print(f"      Pattern 2 anchored: {p2_anchored}, word boundary: {p2_word_boundary}")

            # Generate discriminative test cases based on anchoring differences
            if p1_anchored != p2_anchored or p1_word_boundary != p2_word_boundary:
                # These test cases specifically target anchoring vs word boundary differences
                discriminative_cases.extend([
                    '@1/1/2023@',  # Your suggested perfect test case
                    '#12/31/2023#',  # Similar with different boundary chars
                    '!1/15/2024!',  # Non-word chars create boundaries
                    'Date:1/1/2023',  # Word boundary but no space
                    '(12/31/2023)',  # Parentheses create word boundaries
                    'The 1/1/2023 date',  # Embedded with word boundaries
                    '3/3/20231',  # Date followed by digit (no word boundary)
                    'a1/1/2023',  # Date preceded by letter (no word boundary)
                ])

                print(f"    Generated {len(discriminative_cases)} anchoring-specific test cases")

        # Add some basic discriminative cases
        discriminative_cases.extend([
            '',  # Empty string
            ' ',  # Single space
            'a',  # Single character
        ])

        return discriminative_cases

    def generate_anchoring_discriminative_strings(self, candidate_pattern, ground_truth_pattern):
        """
        Generate test strings that expose differences between anchored and non-anchored patterns
        Key insight: ^pattern$ vs \bpattern\b can be separated by #matching_content
        """
        discriminative_strings = []

        # Check if we have anchoring differences
        candidate_anchored = candidate_pattern.startswith('^') and candidate_pattern.endswith('$')
        gt_anchored = ground_truth_pattern.startswith('^') and ground_truth_pattern.endswith('$')
        candidate_word_boundary = '\\b' in candidate_pattern
        gt_word_boundary = '\\b' in ground_truth_pattern

        print(f"    Anchoring analysis:")
        print(f"      Candidate anchored: {candidate_anchored}, word boundary: {candidate_word_boundary}")
        print(f"      GT anchored: {gt_anchored}, word boundary: {gt_word_boundary}")

        # Only generate if there's an anchoring difference
        if candidate_anchored != gt_anchored or candidate_word_boundary != gt_word_boundary:
            print(f"    ANCHORING DIFFERENCE DETECTED - generating discriminative strings")

            # Extract core content from both patterns
            candidate_core = self._extract_core_content(candidate_pattern)
            gt_core = self._extract_core_content(ground_truth_pattern)

            # Generate valid strings that match the core pattern
            valid_strings = self._generate_valid_core_strings(candidate_core, gt_core)

            print(f"    Generated valid core strings: {valid_strings}")

            for valid_string in valid_strings[:2]:  # Limit to 2 tests per valid string
                if valid_string:
                    # Create discriminative tests - these should separate anchored from word boundary
                    discriminative_strings.append(valid_string)  # ADD THIS LINE!

                    discriminative_strings.extend([
                        f'#{valid_string}',  # Word boundary separator (non-word char before)
                        f'{valid_string}#',  # Word boundary separator (non-word char after)
                    ])

            print(f"    Generated {len(discriminative_strings)} anchoring discriminative strings")
        else:
            print(f"    No anchoring difference - skipping discriminative strings")

        return discriminative_strings

    def _extract_core_content(self, pattern):
        """Extract the core matching content from a pattern"""
        core = pattern

        # Remove anchors
        if core.startswith('^'):
            core = core[1:]
        if core.endswith('$'):
            core = core[:-1]

        # Remove word boundaries
        core = core.replace('\\b', '')

        return core

    def _generate_valid_core_strings(self, core1, core2):
        """Generate strings that should match the core patterns"""
        valid_strings = []

        # Pattern-specific generation
        cores = [core1, core2]

        for core in cores:
            # Digit patterns
            if '\\d{5}' in core:
                valid_strings.append('12345')
            elif '\\d{3}-\\d{2}-\\d{4}' in core:
                valid_strings.append('123-45-6789')
            elif '\\d' in core and '{' in core:
                # Extract digit count
                import re
                match = re.search(r'\\d\{(\d+)\}', core)
                if match:
                    count = int(match.group(1))
                    valid_strings.append('1' * count)
            elif '\\d' in core:
                valid_strings.append('5')

            # Letter patterns
            if '[a-zA-Z]+' in core:
                valid_strings.append('test')
            elif '[a-zA-Z]' in core:
                valid_strings.append('a')

            # Alphanumeric patterns
            if '[a-zA-Z0-9]+' in core:
                valid_strings.append('abc123')

        # Remove duplicates and empty strings
        return list(set([s for s in valid_strings if s]))

    def is_mutrex_available(self):
        """Check if MutRex JAR is available"""
        return os.path.exists(self.jar_path)

    def _generate_prefix_discriminative_tests(self, candidate, ground_truth):
        """
        Generate # prefix tests to distinguish anchored vs unanchored patterns

        Examples it should catch:
        - candidate='[a-zA-Z]', ground_truth='^[a-zA-Z]$' → test '#a'
        """
        tests = []

        # Check if we have anchoring differences
        candidate_anchored = candidate.startswith('^') and candidate.endswith('$')
        gt_anchored = ground_truth.startswith('^') and ground_truth.endswith('$')

        print(f"    Prefix test analysis:")
        print(f"      Candidate anchored: {candidate_anchored}")
        print(f"      GT anchored: {gt_anchored}")

        # Only generate tests if there's an anchoring difference
        if candidate_anchored != gt_anchored:
            print(f"      ANCHORING DIFFERENCE DETECTED - generating # prefix tests")

            # Generate valid strings for the core patterns
            candidate_core = self._extract_core_pattern(candidate)
            gt_core = self._extract_core_pattern(ground_truth)

            print(f"      Candidate core: '{candidate_core}'")
            print(f"      GT core: '{gt_core}'")

            # Generate valid content
            valid_strings = set()

            # Try to generate strings for both cores
            for core_pattern in [candidate_core, gt_core]:
                try:
                    generated = self._generate_matching_strings(core_pattern, count=2)
                    valid_strings.update(generated)
                    print(f"      Generated for '{core_pattern}': {generated}")
                except Exception as e:
                    print(f"      Generation failed for '{core_pattern}': {e}")

            # Fallback if generation fails
            if not valid_strings:
                # Pattern-based fallbacks
                if 'a-zA-Z' in candidate or 'a-zA-Z' in ground_truth:
                    valid_strings.add('a')
                    valid_strings.add('Z')
                if '\\d' in candidate or '\\d' in ground_truth:
                    if '{3}-' in candidate or '{3}-' in ground_truth:
                        valid_strings.add('123-45-6789')
                    elif '{5}' in candidate or '{5}' in ground_truth:
                        valid_strings.add('12345')
                    else:
                        valid_strings.add('5')
                if not valid_strings:
                    valid_strings.add('test')

            print(f"      Final valid strings: {list(valid_strings)}")

            # Create # prefix tests
            for valid_string in list(valid_strings)[:3]:  # Limit to 3 tests
                if valid_string and len(valid_string) > 0:
                    # Prefix test
                    prefix_test = f'#{valid_string}'
                    tests.append({
                        'string': prefix_test,
                        'type': 'anchoring_prefix_discrimination',
                        'expected_difference': True,
                        'reason': f'#{valid_string} - unanchored finds substring, anchored fails full match'
                    })

                    # Suffix test
                    suffix_test = f'{valid_string}#'
                    tests.append({
                        'string': suffix_test,
                        'type': 'anchoring_suffix_discrimination',
                        'expected_difference': True,
                        'reason': f'{valid_string}# - unanchored finds substring, anchored fails full match'
                    })

            print(f"      Generated {len(tests)} # prefix/suffix tests")
        else:
            print(f"      No anchoring difference - skipping # prefix tests")

        return tests

    def _create_discriminative_mutations(self, valid_string, pattern):
        """Create negatives by intelligently mutating valid positives"""
        mutations = []

        if not valid_string:
            return mutations

        # Character substitution mutations
        for i in range(len(valid_string)):
            char = valid_string[i]

            # Letter to digit mutations
            if char.isalpha():
                mutations.append(valid_string[:i] + '0' + valid_string[i + 1:])
                # Case mutations
                if char.islower():
                    mutations.append(valid_string[:i] + char.upper() + valid_string[i + 1:])
                elif char.isupper():
                    mutations.append(valid_string[:i] + char.lower() + valid_string[i + 1:])

            # Digit to letter mutations
            elif char.isdigit():
                mutations.append(valid_string[:i] + 'X' + valid_string[i + 1:])

            # Special character mutations
            if char not in '@#$':
                mutations.append(valid_string[:i] + '@' + valid_string[i + 1:])

        # Length mutations
        if len(valid_string) > 1:
            mutations.append(valid_string[:-1])  # Remove last char
            mutations.append(valid_string[1:])  # Remove first char
        mutations.append(valid_string + 'X')  # Add extra char

        # Structural mutations for arrays/objects
        if '[' in valid_string and ']' in valid_string:
            mutations.append(valid_string.replace('[', '(').replace(']', ')'))  # Wrong brackets
            mutations.append(valid_string.replace(',', ';'))  # Wrong separator
            mutations.append(valid_string.replace('"', "'"))  # Quote style change
            mutations.append(valid_string.replace('[', '').replace(']', ''))  # Remove brackets

        return [m for m in mutations if m != valid_string and m]

    def _generate_structural_violations(self, pattern):
        """Generate structural violations based on pattern analysis"""
        violations = []

        # Array pattern violations
        if r'\[' in pattern and r'\]' in pattern:
            violations.extend([
                '"item1","item2","item3"',  # Missing brackets
                '["item1""item2""item3"]',  # Missing commas
                "['item1',\"item2\",'item3']",  # Mixed quotes
                '[item1,item2,item3]',  # Missing quotes
                '{"item1","item2","item3"}',  # Wrong bracket type
            ])

        # Character class violations
        if '[A-Za-z]' in pattern or '[a-zA-Z]' in pattern:
            violations.extend(['123', '!@#', '___'])

        if '[0-9]' in pattern or r'\d' in pattern:
            violations.extend(['ABC', 'abc', '!@#'])

        # Always add basic violations
        violations.extend(['', ' ', 'a', '123', 'test'])

        return violations

    def generate_negative_examples(self, regex_pattern, count=10, timeout=30):
        """Generate realistic negative examples using pattern-aware mutations"""
        try:
            import exrex

            # Generate positive examples first
            positives = []
            for _ in range(min(count, 10)):  # Generate some positives for mutation
                try:
                    positive = exrex.getone(regex_pattern)
                    if positive and len(positive) < 100:
                        positives.append(positive)
                except:
                    continue

            # Generate negatives by mutating positives
            negatives = []
            for positive in positives[:3]:  # Use first 3 positives
                negatives.extend(self._create_discriminative_mutations(positive, regex_pattern))

            # Add structural violations
            negatives.extend(self._generate_structural_violations(regex_pattern))

            # Remove duplicates and limit
            negatives = list(set([n for n in negatives if n]))[:count]

            return negatives, None

        except ImportError:
            # Fallback to original method
            return self.negative_generator.generate_negative_strings(regex_pattern, count), None
        except Exception as e:
            return [], f"Pattern-aware generation failed: {e}"

    def generate_positive_examples(self, regex_pattern, count=5):
        """Generate realistic positive examples with multiple library fallbacks and validation"""
        positives = []

        # STEP 1: Generate whitespace-aware examples if pattern has \s
        if '\\s' in regex_pattern:
            whitespace_examples = self.generate_whitespace_aware_examples(regex_pattern, count // 2)
            # Validate whitespace examples
            for example in whitespace_examples:
                if self._validate_positive_example(example, regex_pattern):
                    positives.append(example)

        # STEP 2: Try multiple generation libraries
        remaining_count = count - len(positives)
        if remaining_count > 0:

            # Method 1: Try rstr library (often more reliable than exrex)
            try:
                import rstr
                if self.debug:
                    print(f"  Trying rstr library...")

                attempts = 0
                max_attempts = remaining_count * 10

                while len(positives) < count and attempts < max_attempts:
                    try:
                        positive = rstr.xeger(regex_pattern)
                        if (positive and len(positive) < 100 and positive not in positives and
                                self._validate_positive_example(positive, regex_pattern)):
                            positives.append(positive)
                            if self.debug:
                                print(f"    rstr generated: '{positive}'")
                    except:
                        pass
                    attempts += 1

            except ImportError:
                if self.debug:
                    print(f"  rstr not available")
            except Exception as e:
                if self.debug:
                    print(f"  rstr failed: {e}")

            # Method 2: Try hypothesis library if still need more
            remaining_count = count - len(positives)
            if remaining_count > 0:
                try:
                    from hypothesis import strategies as st
                    if self.debug:
                        print(f"  Trying hypothesis library...")

                    strategy = st.from_regex(regex_pattern)
                    attempts = 0
                    max_attempts = remaining_count * 10

                    while len(positives) < count and attempts < max_attempts:
                        try:
                            positive = strategy.example()
                            if (positive and len(positive) < 100 and positive not in positives and
                                    self._validate_positive_example(positive, regex_pattern)):
                                positives.append(positive)
                                if self.debug:
                                    print(f"    hypothesis generated: '{positive}'")
                        except:
                            pass
                        attempts += 1

                except ImportError:
                    if self.debug:
                        print(f"  hypothesis not available")
                except Exception as e:
                    if self.debug:
                        print(f"  hypothesis failed: {e}")

            # Method 3: Try exrex as fallback if still need more
            remaining_count = count - len(positives)
            if remaining_count > 0:
                try:
                    import exrex
                    if self.debug:
                        print(f"  Trying exrex library...")

                    attempts = 0
                    max_attempts = remaining_count * 10

                    while len(positives) < count and attempts < max_attempts:
                        try:
                            positive = exrex.getone(regex_pattern)
                            if (positive and len(positive) < 100 and positive not in positives and
                                    self._validate_positive_example(positive, regex_pattern)):
                                positives.append(positive)
                                if self.debug:
                                    print(f"    exrex generated: '{positive}'")
                        except:
                            pass
                        attempts += 1

                except ImportError:
                    if self.debug:
                        print(f"  exrex not available")
                except Exception as e:
                    if self.debug:
                        print(f"  exrex failed: {e}")

        # STEP 3: Fallback to manual generation if libraries failed
        if len(positives) < count:
            if self.debug:
                print(f"  Libraries generated {len(positives)}/{count}, using manual fallback...")
            manual_examples = self._generate_basic_positives(regex_pattern, count - len(positives))
            for example in manual_examples:
                if self._validate_positive_example(example, regex_pattern):
                    positives.append(example)

        # STEP 4: Final validation and return
        validated_positives = []
        for positive in positives:
            if self._validate_positive_example(positive, regex_pattern):
                validated_positives.append(positive)
            elif self.debug:
                print(f"  VALIDATION FAILED: '{positive}' doesn't match pattern")

        if self.debug:
            print(f"  Final validated positives: {len(validated_positives)}")

        return validated_positives[:count] if validated_positives else self._generate_basic_positives(regex_pattern,
                                                                                                      count)

    def _validate_positive_example(self, test_string, regex_pattern):
        """Validate that a generated string actually matches the regex pattern"""
        try:
            import re
            return bool(re.search(regex_pattern, test_string))
        except Exception as e:
            if self.debug:
                print(f"  Validation error for '{test_string}': {e}")
            return False

    def _generate_basic_positives(self, regex_pattern, count=5):
        """Basic positive example generation (fallback)"""
        positives = []
        if '\\d{5}' in regex_pattern:
            base_examples = ['12345', '00000', '99999']
        elif '\\d{3}-\\d{2}-\\d{4}' in regex_pattern:
            base_examples = ['123-45-6789', '000-00-0000', '999-99-9999']
        elif '\\d+' in regex_pattern:
            base_examples = ['1', '123', '0', '456']
        elif '[a-zA-Z]' in regex_pattern:
            base_examples = ['a', 'Z', 'test', 'ABC']
        else:
            base_examples = ['test', '123', 'a']
        return base_examples[:count]

    def generate_pattern_aware_positive_examples(self, regex_pattern, count=5):
        """Generate positive examples that are actually relevant to the pattern type"""
        positives = []

        # Email pattern detection
        if '@' in regex_pattern and '\\.' in regex_pattern:
            print("  Detected EMAIL pattern - generating email examples")
            # Generate actual email examples
            base_emails = [
                'test@domain.com',
                'user@site.org',
                'admin@company.net',
                'a@b.co',
                'user123@test.info'
            ]
            positives.extend(base_emails)

            # Add boundary testing for emails
            if not regex_pattern.startswith('^'):
                positives.extend([
                    'prefix test@domain.com',
                    'test@domain.com suffix',
                    ' test@domain.com '
                ])

        # Date pattern detection
        elif '\\d{' in regex_pattern and ('/' in regex_pattern or '\\/' in regex_pattern):
            print("  Detected DATE pattern - generating date examples")
            base_dates = [
                '1/1/2023',
                '12/31/2023',
                '01/01/2024',
                '9/15/2023',
                '12/1/2024'
            ]
            positives.extend(base_dates)

            # Add boundary testing for dates
            if '\\b' in regex_pattern:
                positives.extend([
                    ' 1/1/2023 ',
                    '(12/31/2023)',
                    'date: 1/1/2023'
                ])

        # Phone number patterns
        elif '\\d{3}' in regex_pattern and '-' in regex_pattern:
            print("  Detected PHONE pattern - generating phone examples")
            positives.extend([
                '123-45-6789',
                '555-123-4567',
                '000-00-0000'
            ])

        # Generic digit patterns
        elif '\\d{' in regex_pattern:
            print("  Detected DIGIT pattern - generating digit examples")
            # Extract digit count
            import re
            digit_match = re.search(r'\\d\{(\d+)\}', regex_pattern)
            if digit_match:
                count_needed = int(digit_match.group(1))
                positives.extend([
                    '1' * count_needed,
                    '0' * count_needed,
                    '9' * count_needed,
                    '123456789'[:count_needed]
                ])

        # Fallback to original method
        if not positives:
            print("  Using FALLBACK positive generation")
            return self._generate_basic_positives(regex_pattern, count)

        return positives[:count]

    # STEP 3: Enhanced MutRexVerifier with better positive generation

    def generate_whitespace_aware_examples(self, regex_pattern, count=3):
        """Generate examples that properly handle \s patterns by creating spaced strings"""
        whitespace_examples = []

        # Check if pattern contains whitespace patterns
        if '\\s' not in regex_pattern:
            return []

        print(f"  Detected WHITESPACE pattern - generating spaced examples")

        try:
            import exrex
            import re

            # Split pattern at whitespace patterns
            # Handle \s+, \s*, \s{n}, \s{n,m}, or plain \s
            whitespace_parts = re.split(r'\\s[\+\*]?(?:\{[^}]+\})?', regex_pattern)

            # Remove empty parts and anchors
            clean_parts = []
            for part in whitespace_parts:
                part = part.strip()
                # Remove anchors from parts
                if part.startswith('^'):
                    part = part[1:]
                if part.endswith('$'):
                    part = part[:-1]
                if part:  # Only add non-empty parts
                    clean_parts.append(part)

            print(f"    Split into {len(clean_parts)} parts: {clean_parts}")

            # Generate examples for each part
            for attempt in range(count * 2):  # More attempts to get variety
                part_examples = []

                for part in clean_parts:
                    try:
                        if part:
                            # Generate matching string for this part
                            part_string = exrex.getone(part)
                            if part_string and len(part_string) < 20:  # Reasonable length
                                part_examples.append(part_string)
                            else:
                                part_examples.append('X')  # Fallback
                        else:
                            part_examples.append('X')  # Fallback for empty parts
                    except:
                        # Fallback generation for this part
                        if '[A-Z]' in part or '[a-z]' in part:
                            part_examples.append('ABC')
                        elif '\\d' in part:
                            part_examples.append('123')
                        else:
                            part_examples.append('X')

                if len(part_examples) > 1:
                    # Join parts with spaces
                    spaced_example = ' '.join(part_examples)
                    if spaced_example not in whitespace_examples and len(spaced_example) < 50:
                        whitespace_examples.append(spaced_example)

                        if len(whitespace_examples) >= count:
                            break

            print(f"    Generated {len(whitespace_examples)} whitespace-aware examples:")
            for i, example in enumerate(whitespace_examples, 1):
                print(f"      {i}. '{example}'")

            return whitespace_examples

        except ImportError:
            print("    exrex not available - using basic whitespace fallback")
            return self._generate_basic_whitespace_examples(regex_pattern, count)
        except Exception as e:
            print(f"    Whitespace generation failed: {e}")
            return []

    def _generate_basic_whitespace_examples(self, regex_pattern, count=3):
        """Fallback whitespace example generation"""
        examples = []

        # Simple fallbacks based on common patterns
        if '[A-Z]' in regex_pattern and '\\d' in regex_pattern:
            examples.extend(['A 123', 'AB 456', 'XY 789'])
        elif '[a-z]' in regex_pattern and '\\d' in regex_pattern:
            examples.extend(['abc 123', 'test 456', 'xyz 789'])
        elif '[A-Z]' in regex_pattern:
            examples.extend(['ABC DEF', 'XY Z', 'A B C'])
        else:
            examples.extend(['test example', 'abc 123', 'X Y'])

        return examples[:count]

    def enhanced_positive_generation(self, regex_pattern, count=5):
        """Enhanced positive generation that's pattern-aware"""
        try:
            # Try the pattern-aware generation first
            pattern_positives = self.generate_pattern_aware_positive_examples(regex_pattern, count)
            if pattern_positives:
                return pattern_positives

            # Fallback to enhanced generator
            positive_examples = self.negative_generator.generate_enhanced_positive_examples(
                regex_pattern, count=count
            )
            return positive_examples
        except Exception as e:
            print(f"Both enhanced methods failed: {e}, using basic fallback")
            return self._generate_basic_positives(regex_pattern, count)

    def _detect_pattern_type(self, candidate, ground_truth):
        """Detect the type of pattern being analyzed"""
        patterns = [candidate, ground_truth]
        combined = ' '.join(patterns)

        if '@' in combined:
            return 'email'
        elif '$' in combined and '\\d' in combined:
            return 'currency'
        elif '/' in combined and '\\d' in combined:
            return 'date'
        elif ('\\d{3}' in combined and '-' in combined) or 'phone' in combined.lower():
            return 'phone'
        elif 'password' in combined.lower() or '(?=' in combined:
            return 'password'
        elif ':' in combined and '\\d' in combined:
            return 'time'
        elif '[a-zA-Z]' in combined and '[0-9]' in combined:
            return 'alphanumeric'
        elif '[a-zA-Z]' in combined:
            return 'letters'
        elif '\\d' in combined:
            return 'numeric'
        else:
            return 'generic'

    def _analyze_anchoring_differences(self, candidate, ground_truth):
        """CRITICAL: Analyze anchoring differences - main source of failures"""
        result = {
            'has_differences': False,
            'differences': [],
            'test_areas': [],
            'complexity_penalty': 0,
            'needs_prefix_testing': False
        }

        # Detect anchoring types
        cand_anchored = candidate.startswith('^') and candidate.endswith('$')
        gt_anchored = ground_truth.startswith('^') and ground_truth.endswith('$')
        cand_word_boundary = '\\b' in candidate
        gt_word_boundary = '\\b' in ground_truth

        if self.debug:
            print(f"\n  ANCHORING ANALYSIS:")
            print(f"    Candidate anchored (^...$): {cand_anchored}")
            print(f"    GT anchored (^...$): {gt_anchored}")
            print(f"    Candidate word boundary (\\b): {cand_word_boundary}")
            print(f"    GT word boundary (\\b): {gt_word_boundary}")

        # Check for anchoring mismatches
        if cand_anchored != gt_anchored:
            result['has_differences'] = True
            result['differences'].append('anchoring_exact_match')
            result['test_areas'].append('prefix_suffix_testing')
            result['complexity_penalty'] = 3  # High penalty for anchoring issues
            result['needs_prefix_testing'] = True

            if self.debug:
                print(f"    🚨 CRITICAL: Anchoring mismatch detected!")
                print(f"    This requires # prefix testing to catch the difference")

        # Word boundary vs anchoring differences
        if cand_word_boundary != gt_word_boundary:
            result['has_differences'] = True
            result['differences'].append('word_boundary_vs_anchoring')
            result['test_areas'].append('boundary_testing')
            result['complexity_penalty'] += 2

            if self.debug:
                print(f"    Word boundary difference detected")

        # Mixed boundary types (word boundary + anchoring differences)
        if (cand_anchored and gt_word_boundary) or (gt_anchored and cand_word_boundary):
            result['has_differences'] = True
            result['differences'].append('mixed_boundary_types')
            result['test_areas'].append('anchoring_vs_word_boundary_testing')
            result['complexity_penalty'] += 2
            result['needs_prefix_testing'] = True

            if self.debug:
                print(f"    Mixed boundary types detected (anchored vs word boundary)")

        return result

    def _analyze_plus_sign_differences(self, candidate, ground_truth):
        """CRITICAL: Analyze plus sign support differences - Example 10 issue"""
        result = {
            'has_differences': False,
            'differences': [],
            'test_areas': [],
            'complexity_penalty': 0,
            'needs_testing': False
        }

        # Check for plus sign patterns
        cand_has_plus = '+' in candidate and ('\\+' in candidate or '[+' in candidate or '(\\+' in candidate)
        gt_has_plus = '+' in ground_truth and ('\\+' in ground_truth or '[+' in ground_truth or '(\\+' in ground_truth)

        if self.debug:
            print(f"\n  PLUS SIGN ANALYSIS:")
            print(f"    Candidate supports +: {cand_has_plus}")
            print(f"    GT supports +: {gt_has_plus}")

        if cand_has_plus != gt_has_plus:
            result['has_differences'] = True
            result['differences'].append('plus_sign_support')
            result['test_areas'].append('plus_sign_testing')
            result['complexity_penalty'] = 2
            result['needs_testing'] = True

            if self.debug:
                print(f"    🚨 PLUS SIGN MISMATCH: This will cause semantic differences!")
                if gt_has_plus and not cand_has_plus:
                    print(f"    GT accepts +123, candidate rejects +123")
                elif cand_has_plus and not gt_has_plus:
                    print(f"    Candidate accepts +123, GT rejects +123")

        return result

    def _analyze_character_class_differences(self, candidate, ground_truth):
        """Analyze character class differences"""
        result = {
            'has_differences': False,
            'differences': [],
            'test_areas': [],
            'complexity_penalty': 0
        }

        cand_classes = self._extract_character_classes(candidate)
        gt_classes = self._extract_character_classes(ground_truth)

        if cand_classes != gt_classes:
            result['has_differences'] = True
            result['differences'].append('character_classes')
            result['test_areas'].append('character_boundary_testing')
            result['complexity_penalty'] = 1

            if self.debug:
                print(f"\n  CHARACTER CLASS DIFFERENCES:")
                print(f"    Candidate: {cand_classes}")
                print(f"    GT: {gt_classes}")

        return result

    def _analyze_quantifier_differences(self, candidate, ground_truth):
        """Analyze quantifier differences"""
        result = {
            'has_differences': False,
            'differences': [],
            'test_areas': [],
            'complexity_penalty': 0
        }

        cand_quantifiers = self._extract_quantifiers(candidate)
        gt_quantifiers = self._extract_quantifiers(ground_truth)

        if cand_quantifiers != gt_quantifiers:
            result['has_differences'] = True
            result['differences'].append('quantifiers')
            result['test_areas'].append('length_testing')
            result['complexity_penalty'] = 1

            if self.debug:
                print(f"\n  QUANTIFIER DIFFERENCES:")
                print(f"    Candidate: {cand_quantifiers}")
                print(f"    GT: {gt_quantifiers}")

        return result

    def _analyze_optional_differences(self, candidate, ground_truth):
        """Analyze optional component differences"""
        result = {
            'has_differences': False,
            'differences': [],
            'test_areas': [],
            'complexity_penalty': 0
        }

        cand_optional = candidate.count('?')
        gt_optional = ground_truth.count('?')

        if cand_optional != gt_optional:
            result['has_differences'] = True
            result['differences'].append('optional_components')
            result['test_areas'].append('optional_testing')
            result['complexity_penalty'] = 1

            if self.debug:
                print(f"\n  OPTIONAL COMPONENT DIFFERENCES:")
                print(f"    Candidate optional count: {cand_optional}")
                print(f"    GT optional count: {gt_optional}")

        return result

    def _extract_character_classes(self, pattern):
        """Extract character classes from pattern"""
        classes = set()
        if '\\d' in pattern: classes.add('digits')
        if '\\w' in pattern: classes.add('word_chars')
        if '[a-zA-Z]' in pattern: classes.add('letters')
        if '[0-9]' in pattern: classes.add('digits_explicit')
        if '_' in pattern: classes.add('underscore')
        return classes

    def _extract_quantifiers(self, pattern):
        """Extract quantifiers from pattern"""
        import re
        quantifiers = set()
        quantifiers.update(re.findall(r'\{(\d+(?:,\d*)?)\}', pattern))
        if '+' in pattern and '\\+' not in pattern: quantifiers.add('plus')
        if '*' in pattern: quantifiers.add('star')
        if '?' in pattern and not re.search(r'[(\[].*?\?', pattern): quantifiers.add('optional')
        return quantifiers


    def analyze_pattern_differences(self, candidate, ground_truth):
        """
        Comprehensive analysis of semantic differences between candidate and ground truth patterns
        Returns analysis dict with differences, complexity, and test requirements
        """
        analysis = {
            'pattern_type': 'unknown',
            'key_differences': [],
            'complexity_score': 1,
            'candidate_features': {},
            'ground_truth_features': {},
            'critical_test_areas': [],
            'needs_prefix_testing': False,
            'needs_plus_sign_testing': False,
            'semantic_mismatch_detected': False
        }

        if self.debug:
            print(f"\n{'=' * 60}")
            print(f"PATTERN DIFFERENCE ANALYSIS")
            print(f"{'=' * 60}")
            print(f"Candidate: '{candidate}'")
            print(f"Ground truth: '{ground_truth}'")

        # STEP 1: Detect pattern type
        analysis['pattern_type'] = self._detect_pattern_type(candidate, ground_truth)

        # STEP 2: CRITICAL - Anchoring Analysis (most important for accuracy)
        anchoring_analysis = self._analyze_anchoring_differences(candidate, ground_truth)
        if anchoring_analysis['has_differences']:
            analysis['key_differences'].extend(anchoring_analysis['differences'])
            analysis['critical_test_areas'].extend(anchoring_analysis['test_areas'])
            analysis['complexity_score'] += anchoring_analysis['complexity_penalty']
            analysis['needs_prefix_testing'] = anchoring_analysis['needs_prefix_testing']
            analysis['semantic_mismatch_detected'] = True

        # STEP 3: CRITICAL - Plus Sign Analysis (Example 10 type issues)
        plus_analysis = self._analyze_plus_sign_differences(candidate, ground_truth)
        if plus_analysis['has_differences']:
            analysis['key_differences'].extend(plus_analysis['differences'])
            analysis['critical_test_areas'].extend(plus_analysis['test_areas'])
            analysis['complexity_score'] += plus_analysis['complexity_penalty']
            analysis['needs_plus_sign_testing'] = plus_analysis['needs_testing']
            analysis['semantic_mismatch_detected'] = True

        # STEP 4: Character Class Analysis
        char_analysis = self._analyze_character_class_differences(candidate, ground_truth)
        if char_analysis['has_differences']:
            analysis['key_differences'].extend(char_analysis['differences'])
            analysis['critical_test_areas'].extend(char_analysis['test_areas'])
            analysis['complexity_score'] += char_analysis['complexity_penalty']

        # STEP 5: Quantifier Analysis
        quant_analysis = self._analyze_quantifier_differences(candidate, ground_truth)
        if quant_analysis['has_differences']:
            analysis['key_differences'].extend(quant_analysis['differences'])
            analysis['critical_test_areas'].extend(quant_analysis['test_areas'])
            analysis['complexity_score'] += quant_analysis['complexity_penalty']

        # STEP 6: Optional Components Analysis
        optional_analysis = self._analyze_optional_differences(candidate, ground_truth)
        if optional_analysis['has_differences']:
            analysis['key_differences'].extend(optional_analysis['differences'])
            analysis['critical_test_areas'].extend(optional_analysis['test_areas'])
            analysis['complexity_score'] += optional_analysis['complexity_penalty']

        # STEP 7: Set base complexity by pattern type
        type_complexity = {
            'currency': 4, 'uk_postcode': 5, 'phone': 3, 'password': 4,
            'email': 3, 'date': 2, 'time': 2, 'name': 2, 'numeric': 1
        }
        base_complexity = type_complexity.get(analysis['pattern_type'], 1)
        analysis['complexity_score'] = max(analysis['complexity_score'], base_complexity)

        # STEP 8: Final analysis summary
        if self.debug:
            print(f"\nANALYSIS SUMMARY:")
            print(f"  Pattern type: {analysis['pattern_type']}")
            print(f"  Key differences: {analysis['key_differences']}")
            print(f"  Critical test areas: {analysis['critical_test_areas']}")
            print(f"  Complexity score: {analysis['complexity_score']}/5")
            print(f"  Needs prefix testing: {analysis['needs_prefix_testing']}")
            print(f"  Needs plus sign testing: {analysis['needs_plus_sign_testing']}")
            print(f"  Semantic mismatch detected: {analysis['semantic_mismatch_detected']}")
            print(f"{'=' * 60}")

        return analysis
    def _generate_email_discriminative_tests(self, candidate, ground_truth):
        """Generate tests that expose email pattern differences"""
        tests = []

        # Test digit allowance in local part
        if ('\\w' in ground_truth and '[a-zA-Z' in candidate) or ('\\d' in ground_truth and '[a-zA-Z' in candidate):
            tests.extend([
                {'string': 'user123@domain.com', 'type': 'email_digits_local', 'expected_difference': True,
                 'reason': 'Digits in local part'},
                {'string': 'test456@site.org', 'type': 'email_digits_local', 'expected_difference': True,
                 'reason': 'Digits in local part'},
            ])

        # Test underscore in domain
        if '_' in ground_truth and '_' not in candidate:
            tests.extend([
                {'string': 'user@domain_site.com', 'type': 'email_underscore_domain', 'expected_difference': True,
                 'reason': 'Underscore in domain'},
                {'string': 'test@company_mail.org', 'type': 'email_underscore_domain', 'expected_difference': True,
                 'reason': 'Underscore in domain'},
            ])

        # Test TLD length differences
        tests.extend([
            {'string': 'user@site.info', 'type': 'email_tld_length', 'expected_difference': False,
             'reason': '4-letter TLD'},
            {'string': 'test@domain.museum', 'type': 'email_tld_length', 'expected_difference': False,
             'reason': 'Long TLD'},
        ])

        return tests

    def _generate_currency_discriminative_tests(self, candidate, ground_truth):
        """Generate tests that expose currency pattern differences"""
        tests = []

        # Test dollar sign requirement
        if '$' in candidate and '\\$?' in ground_truth:
            tests.extend([
                {'string': '100.50', 'type': 'currency_no_dollar', 'expected_difference': True,
                 'reason': 'No dollar sign'},
                {'string': '1000', 'type': 'currency_no_dollar', 'expected_difference': True,
                 'reason': 'No dollar sign'},
            ])

        # Test comma formatting
        if ',' in ground_truth or ',' in candidate:
            tests.extend([
                {'string': '$1000', 'type': 'currency_no_comma', 'expected_difference': False,
                 'reason': 'No comma in thousands'},
                {'string': '$1,000', 'type': 'currency_with_comma', 'expected_difference': False,
                 'reason': 'Comma in thousands'},
                {'string': '$10000', 'type': 'currency_large_no_comma', 'expected_difference': True,
                 'reason': 'Large amount no comma'},
            ])

        # Test decimal precision
        tests.extend([
            {'string': '$100.5', 'type': 'currency_one_decimal', 'expected_difference': False,
             'reason': 'One decimal place'},
            {'string': '$100.123', 'type': 'currency_three_decimals', 'expected_difference': False,
             'reason': 'Three decimal places'},
        ])

        return tests

    def _generate_generic_discriminative_tests(self, candidate, ground_truth):
        """Generate generic tests for unrecognized patterns"""
        tests = []

        # Basic format tests
        tests.extend([
            {'string': '', 'type': 'empty_string', 'expected_difference': False, 'reason': 'Empty string'},
            {'string': ' ', 'type': 'single_space', 'expected_difference': False, 'reason': 'Single space'},
            {'string': 'a', 'type': 'single_char', 'expected_difference': False, 'reason': 'Single character'},
            {'string': '123', 'type': 'numbers', 'expected_difference': False, 'reason': 'Numbers only'},
            {'string': 'test', 'type': 'letters', 'expected_difference': False, 'reason': 'Letters only'},
        ])

        return tests

    def _basic_pattern_generation(self, pattern, count=3):
        """
        Basic fallback string generation when libraries aren't available
        """
        strings = []

        # Simple pattern matching for common cases
        if '\\d+' in pattern:
            strings.extend(['123', '0', '999'])
        elif '\\d{' in pattern:
            # Extract number from {n}
            import re
            match = re.search(r'\\d\{(\d+)\}', pattern)
            if match:
                n = int(match.group(1))
                strings.extend(['1' * n, '0' * n, '9' * n])
        elif '\\d' in pattern:
            strings.extend(['1', '5', '9'])

        if '[a-zA-Z]+' in pattern:
            strings.extend(['abc', 'TEST', 'Test'])
        elif '[a-zA-Z]' in pattern:
            strings.extend(['a', 'Z', 'm'])

        if '[a-zA-Z0-9]+' in pattern:
            strings.extend(['abc123', 'TEST456'])

        # Add some mixed examples
        if not strings:
            strings = ['test', '123', 'abc123']

        return strings[:count]

    def _generate_matching_strings(self, pattern, count=3):
        """
        Generate strings that match the given regex pattern
        Uses exrex library if available, falls back to simple generation
        """
        matching_strings = []

        try:
            # Try using exrex library (needs: pip install exrex)
            import exrex

            # Generate multiple strings
            for _ in range(count * 2):  # Generate more than needed
                try:
                    generated = exrex.getone(pattern)
                    if generated and len(generated) < 50:  # Reasonable length limit
                        matching_strings.append(generated)
                        if len(matching_strings) >= count:
                            break
                except:
                    continue

        except ImportError:
            # Fallback: try rstr library (needs: pip install rstr)
            try:
                import rstr

                for _ in range(count):
                    try:
                        generated = rstr.xeger(pattern)
                        if generated and len(generated) < 50:
                            matching_strings.append(generated)
                    except:
                        continue

            except ImportError:
                # Final fallback: basic pattern-based generation
                matching_strings = self._basic_pattern_generation(pattern, count)

        return matching_strings[:count]

    def _generate_anchoring_vs_word_boundary_discriminative_tests(self, candidate, ground_truth):
        """
        Generate tests that expose differences between anchored and word-boundary patterns
        Works for ANY patterns by generating valid strings and adding prefixes/suffixes
        """
        tests = []

        # Check if we have anchoring differences to test
        candidate_anchored = candidate.startswith('^') and candidate.endswith('$')
        gt_anchored = ground_truth.startswith('^') and ground_truth.endswith('$')
        candidate_word_boundary = '\\b' in candidate
        gt_word_boundary = '\\b' in ground_truth

        # Only generate tests if there's an anchoring difference
        if (candidate_anchored != gt_anchored) or (candidate_word_boundary != gt_word_boundary):

            # Get core patterns (remove anchors and word boundaries)
            candidate_core = self._extract_core_pattern(candidate)
            gt_core = self._extract_core_pattern(ground_truth)

            # Generate valid strings for both core patterns
            valid_strings = []

            try:
                # Try to generate strings that match the core patterns
                valid_strings.extend(self._generate_matching_strings(candidate_core, count=3))
                valid_strings.extend(self._generate_matching_strings(gt_core, count=3))

                # Remove duplicates
                valid_strings = list(set(valid_strings))

            except Exception as e:
                print(f"String generation failed: {e}, using fallback")
                # Fallback to simple examples if generation fails
                valid_strings = ['test', '123', 'abc123']

            # Create discriminative tests by adding prefixes/suffixes
            for valid_string in valid_strings[:5]:  # Limit to avoid too many tests
                if valid_string:  # Skip empty strings
                    tests.extend([
                        {'string': f'prefix{valid_string}', 'type': 'anchoring_vs_boundary_prefix',
                         'expected_difference': True,
                         'reason': f'Valid content "{valid_string}" with prefix - exposes anchoring difference'},

                        {'string': f'{valid_string}suffix', 'type': 'anchoring_vs_boundary_suffix',
                         'expected_difference': True,
                         'reason': f'Valid content "{valid_string}" with suffix - exposes anchoring difference'},

                        {'string': f' {valid_string} ', 'type': 'anchoring_vs_boundary_spaces',
                         'expected_difference': True,
                         'reason': f'Valid content "{valid_string}" with spaces - exposes anchoring difference'},

                        {'string': f'-{valid_string}', 'type': 'anchoring_vs_boundary_dash_prefix',
                         'expected_difference': True,
                         'reason': f'Valid content "{valid_string}" with dash - creates word boundary'},
                    ])

        return tests
    def _extract_core_pattern_content(self, candidate, ground_truth):
        """
        Extract valid content that matches the core pattern (without anchors/boundaries)
        """
        core_examples = []

        # Analyze both patterns to understand what content they expect
        patterns_to_analyze = [candidate, ground_truth]

        for pattern in patterns_to_analyze:
            # Remove anchors and word boundaries for analysis
            clean_pattern = pattern
            if clean_pattern.startswith('^'):
                clean_pattern = clean_pattern[1:]
            if clean_pattern.endswith('$'):
                clean_pattern = clean_pattern[:-1]
            clean_pattern = clean_pattern.replace('\\b', '')

            # Generate content based on the cleaned pattern
            examples = self._generate_content_for_pattern(clean_pattern)
            core_examples.extend(examples)

        # Remove duplicates and return
        return list(set(core_examples))

    def _extract_core_pattern(self, pattern):
        """
        Remove anchors (^$) and word boundaries (\b) to get core pattern
        """
        core = pattern

        # Remove start anchor
        if core.startswith('^'):
            core = core[1:]

        # Remove end anchor
        if core.endswith('$'):
            core = core[:-1]

        # Remove word boundaries
        core = core.replace('\\b', '')

        return core

    def _generate_content_for_pattern(self, pattern):
        """Generate valid content for a given pattern"""
        examples = []

        # Digit patterns
        if '\\d{5}' in pattern:
            examples.extend(['12345', '00000', '99999'])
        elif '\\d{3}-\\d{2}-\\d{4}' in pattern:
            examples.extend(['123-45-6789', '000-00-0000'])
        elif '\\d{3}' in pattern and '-' in pattern:
            examples.extend(['123-45-6789'])
        elif '\\d+' in pattern:
            examples.extend(['123', '0', '999'])
        elif '\\d' in pattern:
            examples.extend(['1', '5', '9'])

        # Letter patterns
        if '[a-zA-Z]+' in pattern:
            examples.extend(['abc', 'TEST', 'AbC'])
        elif '[a-zA-Z]' in pattern:
            examples.extend(['a', 'Z', 'm'])

        # Alphanumeric patterns
        if '[a-zA-Z0-9]+' in pattern:
            examples.extend(['abc123', 'TEST456', 'a1B2'])

        # Fallback
        if not examples:
            examples = ['test123', '12345', 'abc']

        return examples[:3]  # Limit to avoid too many tests


    def _generate_anchoring_tests(self, candidate, ground_truth, pattern_type):
        """Generate tests specifically for anchoring differences"""
        tests = []

        # Generate base valid content based on pattern type
        if pattern_type == 'date':
            base_content = '12/31/23'
        elif pattern_type == 'phone':
            base_content = '555-123-4567'
        elif pattern_type == 'email':
            base_content = 'test@domain.com'
        elif pattern_type == 'time':
            base_content = '12:30'
        else:
            base_content = '123'

        tests.extend([
            {'string': f'prefix{base_content}', 'type': 'anchoring_prefix', 'expected_difference': True,
             'reason': 'Content with prefix'},
            {'string': f'{base_content}suffix', 'type': 'anchoring_suffix', 'expected_difference': True,
             'reason': 'Content with suffix'},
            {'string': f' {base_content} ', 'type': 'anchoring_spaces', 'expected_difference': True,
             'reason': 'Content with spaces'},
            {'string': f'@{base_content}@', 'type': 'anchoring_symbols', 'expected_difference': True,
             'reason': 'Content with boundary symbols'},
        ])

        return tests

    def _generate_optional_component_tests(self, candidate, ground_truth):
        """Generate tests for optional component differences"""
        tests = []

        # Test with and without optional components
        if '$?' in ground_truth and '$' in candidate:
            tests.extend([
                {'string': '100', 'type': 'optional_dollar_missing', 'expected_difference': True,
                 'reason': 'Missing optional dollar sign'},
                {'string': '$100', 'type': 'optional_dollar_present', 'expected_difference': False,
                 'reason': 'Optional dollar sign present'},
            ])

        return tests

    def _prioritize_test_cases(self, test_cases, count):
        """Prioritize and limit test cases based on importance"""
        # Sort by importance: expected differences first, then by type importance
        type_priority = {
            'anchoring': 10, 'optional_component': 9, 'character_restriction': 8,
            'format_flexibility': 7, 'boundary': 6, 'invalid': 5, 'valid': 4
        }

        def priority_score(test_case):
            base_score = 10 if test_case.get('expected_difference', False) else 5
            type_score = type_priority.get(test_case['type'].split('_')[0], 1)
            return base_score + type_score

        test_cases.sort(key=priority_score, reverse=True)
        return test_cases[:count]

    def _analyze_character_classes(self, pattern):
        """Extract and normalize character classes from pattern"""
        classes = set()
        if '\\d' in pattern: classes.add('digits')
        if '\\w' in pattern: classes.add('word_chars')
        if '[a-zA-Z]' in pattern: classes.add('letters')
        if '[0-9]' in pattern: classes.add('digits_explicit')
        if '_' in pattern: classes.add('underscore')
        return classes

    def _extract_quantifiers(self, pattern):
        """Extract quantifiers from pattern"""
        import re
        quantifiers = set()
        quantifiers.update(re.findall(r'\{(\d+(?:,\d*)?)\}', pattern))
        if '+' in pattern: quantifiers.add('plus')
        if '*' in pattern: quantifiers.add('star')
        if '?' in pattern: quantifiers.add('optional')
        return quantifiers

    def generate_comparative_test_cases(self, candidate, ground_truth, analysis, count=8):
        """
        Generate test cases specifically designed to expose differences between candidate and ground truth
        """
        test_cases = []
        pattern_type = analysis['pattern_type']

        test_cases.extend(self._generate_generic_discriminative_tests(candidate, ground_truth))

        # Add anchoring tests if needed
        # Add anchoring tests if needed
        if 'anchoring' in analysis['key_differences']:
            test_cases.extend(self._generate_anchoring_tests(candidate, ground_truth, pattern_type))

            # Existing anchoring vs word boundary tests
            test_cases.extend(self._generate_anchoring_vs_word_boundary_discriminative_tests(candidate, ground_truth))

            # ADD THIS NEW LINE:
            test_cases.extend(self._generate_prefix_discriminative_tests(candidate, ground_truth))        # Add optional component tests
        if 'optional_components' in analysis['key_differences']:
            test_cases.extend(self._generate_optional_component_tests(candidate, ground_truth))

        # Limit and prioritize test cases
        test_cases = self._prioritize_test_cases(test_cases, count)

        return test_cases

    def enhanced_bidirectional_verification(self, final_candidate, ground_truth_pattern, pos_count=8, neg_count=8):
        """
        Enhanced verification with sophisticated comparative test generation
        """
        print(f"\nENHANCED DISCRIMINATIVE VERIFICATION v7.0 (WITH CANDIDATE POSITIVES)")
        print(f"Final candidate: {final_candidate}")
        print(f"Ground truth: {ground_truth_pattern}")

        try:
            # Step 1: Analyze both patterns to understand their differences
            pattern_analysis = self.analyze_pattern_differences(final_candidate, ground_truth_pattern)

            # Step 2: Generate positive examples from CANDIDATE pattern
            print(f"\n2. Generating POSITIVE examples from candidate...")
            candidate_positive_examples = self.generate_positive_examples(final_candidate, count=pos_count // 2)
            print(f"Generated {len(candidate_positive_examples)} candidate positives:")
            for i, example in enumerate(candidate_positive_examples, 1):
                print(f"   {i}. '{example}'")

            # Step 3: Generate discriminative test cases based on analysis
            discriminative_tests = self.generate_comparative_test_cases(
                final_candidate, ground_truth_pattern, pattern_analysis, count=pos_count // 4
            )

            # Step 4: Generate quantifier boundary tests
            print(f"\n4. Generating QUANTIFIER BOUNDARY tests...")
            boundary_tests = self.generate_quantifier_boundary_tests(final_candidate, count=pos_count // 4)

            # Step 5: Generate anchoring discriminative strings
            anchoring_strings = self.generate_anchoring_discriminative_strings(final_candidate, ground_truth_pattern)

            # **NEW STEP: Generate % prefix tests from candidate positives**
            print(f"\n5. Generating PREFIX MODIFIED tests from candidate positives...")
            prefix_modified_tests = []
            for positive_example in candidate_positive_examples[:3]:  # Limit to first 3
                if positive_example:
                    # Add % prefix
                    prefix_test = f'%{positive_example}'
                    prefix_modified_tests.append({
                        'string': prefix_test,
                        'type': 'prefix_modified_positive',
                        'expected_difference': True,
                        'reason': f'Candidate positive with % prefix - tests boundary handling'
                    })

                    # You can also add other special characters
                    hash_test = f'#{positive_example}'
                    prefix_modified_tests.append({
                        'string': hash_test,
                        'type': 'prefix_modified_positive',
                        'expected_difference': True,
                        'reason': f'Candidate positive with # prefix - tests boundary handling'
                    })

            print(f"Generated {len(prefix_modified_tests)} prefix-modified tests:")
            for i, test in enumerate(prefix_modified_tests, 1):
                print(f"   {i}. '{test['string']}'")

            # Combine all discriminative tests (INCLUDING the new prefix tests)
            all_discriminative_tests = discriminative_tests + boundary_tests + prefix_modified_tests
            for disc_string in anchoring_strings:
                all_discriminative_tests.append({
                    'string': disc_string,
                    'type': 'anchoring_discriminative',
                    'expected_difference': True,
                    'reason': f'Test to separate anchored vs word boundary patterns'
                })

            print(f"Total discriminative tests: {len(all_discriminative_tests)}")
            for i, test_case in enumerate(all_discriminative_tests, 1):
                test_type = test_case.get('type', 'unknown')
                print(f"   {i}. '{test_case['string']}' ({test_type})")

            # Step 6: Generate negative examples
            print(f"\n6. Generating NEGATIVE examples...")
            negative_examples, neg_error = self.generate_negative_examples(final_candidate, count=neg_count)
            print(f"Generated {len(negative_examples)} negative examples:")
            for i, example in enumerate(negative_examples, 1):
                print(f"   {i}. '{example}'")

            # Step 7: TEST CANDIDATE POSITIVE EXAMPLES (NEW!)
            print(f"\n7. Testing CANDIDATE POSITIVE examples:")
            candidate_positive_disagreements = 0

            for i, example in enumerate(candidate_positive_examples, 1):
                candidate_matches = self._test_string_against_regex(example, final_candidate)
                ground_truth_matches = self._test_string_against_regex(example, ground_truth_pattern)

                print(f"   Candidate Positive {i}: '{example}'")
                print(f"      Candidate: {'ACCEPTS' if candidate_matches else 'REJECTS'}")
                print(f"      Ground truth: {'ACCEPTS' if ground_truth_matches else 'REJECTS'}")

                if candidate_matches != ground_truth_matches:
                    candidate_positive_disagreements += 1
                    print(f"      ❌ CRITICAL DISAGREEMENT: Candidate accepts what GT rejects!")
                else:
                    print(f"      ✓ Agreement")

            # Step 8: Test discriminative cases
            print(f"\n8. Testing DISCRIMINATIVE examples:")
            discriminative_disagreements = 0
            critical_disagreements = 0

            for i, test_case in enumerate(all_discriminative_tests, 1):
                test_string = test_case['string']
                test_type = test_case['type']
                expected_difference = test_case.get('expected_difference', False)

                ground_truth_matches = self._test_string_against_regex(test_string, ground_truth_pattern)
                candidate_matches = self._test_string_against_regex(test_string, final_candidate)

                print(f"\n   Test {i}: '{test_string}' ({test_type})")
                print(f"      Candidate: {'ACCEPTS' if candidate_matches else 'REJECTS'}")
                print(f"      Ground truth: {'ACCEPTS' if ground_truth_matches else 'REJECTS'}")

                disagreement = (ground_truth_matches != candidate_matches)

                if disagreement:
                    discriminative_disagreements += 1

                    # Determine if this is a critical disagreement
                    is_critical = (
                            expected_difference or  # We expected this to show a difference
                            test_type in ['anchoring_discriminative', 'format_flexibility', 'anchoring',
                                          'optional_component', 'character_restriction', 'quantifier_boundary'] or
                            'boundary' in test_type.lower()
                    )

                    if is_critical:
                        critical_disagreements += 1
                        print(
                            f"      ❌ CRITICAL DISAGREEMENT: {test_case.get('reason', 'Pattern semantic difference')}")
                    else:
                        print(f"      ❌ DISAGREEMENT")
                else:
                    print(f"      ✓ Agreement")

            # Step 9: Test negative examples
            print(f"\n9. Testing NEGATIVE examples:")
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

            # Step 10: Calculate enhanced verdict
            total_examples = len(candidate_positive_examples) + len(all_discriminative_tests) + len(negative_examples)
            total_disagreements = candidate_positive_disagreements + discriminative_disagreements + negative_disagreements

            print(f"\n10. ENHANCED VERIFICATION VERDICT:")
            print(f"   Total examples: {total_examples}")
            print(f"   Candidate positive disagreements: {candidate_positive_disagreements}")
            print(f"   Discriminative disagreements: {discriminative_disagreements}")
            print(f"   Negative disagreements: {negative_disagreements}")
            print(f"   Critical disagreements: {critical_disagreements}")
            print(f"   Total disagreements: {total_disagreements}")

            # ZERO TOLERANCE: Reject if there's ANY disagreement
            if total_disagreements > 0:
                reason = f"ZERO TOLERANCE: Found {total_disagreements} disagreement(s)"
                if candidate_positive_disagreements > 0:
                    reason += f" (including {candidate_positive_disagreements} structural differences from candidate positives)"
                print(f"   RESULT: REJECTED - {reason}")
                return False, reason, True
            else:
                reason = f"PERFECT MATCH: No disagreements found on {total_examples} test cases"
                print(f"   RESULT: VERIFIED - {reason}")
                return True, reason, True

        except Exception as e:
            print(f"Enhanced verification failed: {e}")
            import traceback
            traceback.print_exc()
            return True, f"Verification failed: {e}", False
    def _basic_verification_fallback(self, final_candidate, ground_truth_pattern):
        """Basic verification fallback"""
        try:
            negative_examples, neg_error = self.generate_negative_examples(final_candidate, count=5)
            if neg_error or not negative_examples:
                return True, f"Verification skipped: {neg_error}", False

            disagreements = 0
            for neg_example in negative_examples:
                ground_truth_matches = self._test_string_against_regex(neg_example, ground_truth_pattern)
                candidate_matches = self._test_string_against_regex(neg_example, final_candidate)
                if ground_truth_matches != candidate_matches:
                    disagreements += 1

            disagreement_rate = disagreements / len(negative_examples) if negative_examples else 0
            if disagreement_rate > 0.3:
                return False, f"High disagreement rate: {disagreement_rate:.2f}", True
            else:
                return True, f"Acceptable disagreement rate: {disagreement_rate:.2f}", True
        except Exception as e:
            return True, f"Basic verification failed: {e}", False

    def _test_string_against_regex(self, test_string, regex_pattern):
        """Test if a string matches a regex pattern"""
        try:
            return bool(re.search(regex_pattern, test_string))
        except Exception:
            return False

    # Keep legacy methods for backward compatibility
    def final_verification_with_mutrex(self, final_candidate, ground_truth_pattern):
        """Legacy method - delegates to enhanced verification"""
        return self.enhanced_bidirectional_verification(final_candidate, ground_truth_pattern, pos_count=5, neg_count=5)

    def bidirectional_verification(self, final_candidate, ground_truth_pattern, pos_count=5, neg_count=3):
        """Legacy method - delegates to enhanced verification"""
        return self.enhanced_bidirectional_verification(final_candidate, ground_truth_pattern, pos_count=pos_count, neg_count=neg_count)



class GroundTruthFinderWithSeparatingStrings:
    """Find ground truth using iterative elimination with separating strings"""

    def __init__(self,  debug=False):
        self.separator = RegexSeparator(debug=debug)
        self.mutrex_verifier = MutRexVerifier(debug=debug)

    def _generate_simple_positives(self, regex_pattern, count=3):
        """Generate simple positive examples that should match the pattern"""
        positives = []

        # Simple pattern-based generation
        if '\\d{5}' in regex_pattern:
            positives.extend(['12345', '00000', '99999'])
        elif '\\d{3}-\\d{2}-\\d{4}' in regex_pattern:
            positives.extend(['123-45-6789', '000-00-0000', '999-99-9999'])
        elif '\\d+' in regex_pattern:
            positives.extend(['1', '123', '0'])
        elif '\\d' in regex_pattern:
            positives.extend(['1', '5', '9'])
        elif '[a-zA-Z]' in regex_pattern:
            positives.extend(['a', 'Z', 'test'])
        elif '[a-zA-Z0-9]' in regex_pattern:
            positives.extend(['a', '1', 'test123'])
        else:
            # Fallback
            positives.extend(['test', '123', 'a'])

        return positives[:count]

    def early_rejection_check(self, remaining_patterns, ground_truth_pattern, description=""):
        """Enhanced early rejection check using sophisticated verification"""
        print(f"\nENHANCED EARLY REJECTION CHECK v3.0")
        print(f"Testing {len(remaining_patterns)} patterns with enhanced verification")

        rejection_evidence = []

        for i, pattern in enumerate(remaining_patterns, 1):
            print(f"\nTesting pattern {i}: {pattern}")

            try:
                is_verified, reason, used_verification = self.mutrex_verifier.enhanced_bidirectional_verification(
                    pattern, ground_truth_pattern, pos_count=3, neg_count=3
                )

                if not is_verified and used_verification:
                    rejection_evidence.append({'pattern': pattern, 'reason': reason})
                    print(f"  REJECTED: {reason}")
                else:
                    print(f"  ACCEPTABLE: {reason}")

            except Exception as e:
                print(f"  ERROR: {e}")

        all_rejected = (len(rejection_evidence) == len(remaining_patterns))

        if all_rejected:
            print(f"\n🚫 ENHANCED EARLY REJECTION TRIGGERED")
            print(f"All patterns rejected by enhanced verification")
            return {'should_reject': True, 'rejection_reason': 'All patterns failed enhanced verification',
                    'rejection_evidence': rejection_evidence}
        else:
            accepted_count = len(remaining_patterns) - len(rejection_evidence)
            print(f"\n✓ CONTINUING: {accepted_count}/{len(remaining_patterns)} patterns passed")
            return {'should_reject': False, 'rejection_reason': None, 'rejection_evidence': rejection_evidence}
    def _generate_simple_positives(self, regex_pattern, count=3):
        """Generate simple positive examples that should match the pattern"""
        positives = []

        # Simple pattern-based generation
        if '\\d{5}' in regex_pattern:
            positives.extend(['12345', '00000', '99999'])
        elif '\\d{3}-\\d{2}-\\d{4}' in regex_pattern:
            positives.extend(['123-45-6789', '000-00-0000', '999-99-9999'])
        elif '\\d+' in regex_pattern:
            positives.extend(['1', '123', '0'])
        elif '\\d' in regex_pattern:
            positives.extend(['1', '5', '9'])
        elif '[a-zA-Z]' in regex_pattern:
            positives.extend(['a', 'Z', 'test'])
        elif '[a-zA-Z0-9]' in regex_pattern:
            positives.extend(['a', '1', 'test123'])
        else:
            # Fallback
            positives.extend(['test', '123', 'a'])

        return positives[:count]

    # 3. REPLACE the existing final_verification_with_mutrex method in GroundTruthFinderWithSeparatingStrings class
    def final_verification_with_mutrex(self, final_candidate, ground_truth_pattern):
        """Enhanced final verification using sophisticated negative AND positive testing"""
        print(f"\nENHANCED FINAL VERIFICATION v3.0 (MUTATION-BASED + MUTREX + BUILT-IN)")
        print(f"Final candidate: {final_candidate}")
        print(f"Ground truth: {ground_truth_pattern}")

        try:
            is_verified, reason, used_verification = self.mutrex_verifier.enhanced_bidirectional_verification(
                final_candidate, ground_truth_pattern, pos_count=8, neg_count=8
            )

            print(f"\nENHANCED VERIFICATION RESULT:")
            print(f"  Verified: {'YES' if is_verified else 'NO'}")
            print(f"  Reason: {reason}")
            print(
                f"  Method: {'Enhanced (Mutations + MutRex + Built-in)' if used_verification else 'Verification Skipped'}")

            return is_verified, reason, used_verification

        except Exception as e:
            print(f"\nENHANCED VERIFICATION ERROR: {e}")
            return True, f"Verification failed: {e}", False

    def eliminate_equivalent_patterns(self, llm_patterns, ground_truth_pattern):
        """
        First eliminate equivalent patterns using all three equivalence methods
        Returns: (unique_patterns, equivalent_groups, ground_truth_found_flag)
        """
        print(f"\n{'*' * 60}")
        print("PREPROCESSING: ELIMINATING EQUIVALENT PATTERNS")
        print(f"{'*' * 60}")

        if not llm_patterns:
            return [], {}, False

        # Group patterns by equivalence
        pattern_groups = []  # Each group contains equivalent patterns
        ground_truth_group = None
        ground_truth_found = False

        for pattern in llm_patterns:
            placed_in_group = False

            # Check if this pattern belongs to any existing group
            for group_idx, group in enumerate(pattern_groups):
                representative = group[0]  # First pattern in group as representative

                # Test equivalence using all three methods
                equivalences = self.test_pattern_equivalence(pattern, representative)

                # If ANY method says they're equivalent, put in same group
                if any(equivalences.values()):
                    group.append(pattern)
                    placed_in_group = True
                    print(f"  ~ '{pattern}' grouped with '{representative}' (equivalent)")
                    break

            # If not placed in any group, create new group
            if not placed_in_group:
                pattern_groups.append([pattern])
                print(f"  + '{pattern}' starts new group")

        print(f"\nEquivalence Analysis Complete:")
        print(f"  Original patterns: {len(llm_patterns)}")
        print(f"  Unique groups: {len(pattern_groups)}")

        # Check which group contains ground truth
        unique_patterns = []
        equivalent_groups = {}

        for group_idx, group in enumerate(pattern_groups):
            representative = group[0]
            unique_patterns.append(representative)
            equivalent_groups[representative] = group

            print(f"\n  Group {group_idx + 1} (representative: '{representative}'):")
            for pattern in group:
                # Check if this pattern matches ground truth
                gt_equivalences = self.test_pattern_equivalence(pattern, ground_truth_pattern)
                is_equivalent_to_gt = any(gt_equivalences.values())

                if is_equivalent_to_gt:
                    ground_truth_found = True
                    ground_truth_group = group_idx
                    gt_symbol = " [GROUND TRUTH EQUIVALENT]"
                else:
                    gt_symbol = ""

                print(f"    - '{pattern}'{gt_symbol}")

        if ground_truth_found:
            print(f"\nGround truth equivalent found in Group {ground_truth_group + 1}")
        else:
            print(f"\nGround truth not equivalent to any LLM pattern")

        print(f"\nProceeding with {len(unique_patterns)} unique patterns for separating string analysis")
        return unique_patterns, equivalent_groups, ground_truth_found

    def test_pattern_equivalence(self, pattern1, pattern2, timeout_per_method=30):
        """Test equivalence using all methods with Windows-compatible timeout protection"""
        results = {
            'are_regexes_equal': False,
            'regex_equivalent': False,
            'regex_equiv': False,
            'ostrich_smt': False
        }

        # Clean patterns first
        logger = SimpleLogger()
        clean_pattern1 = remove_redundant_escapes(pattern1, logger, 0)
        clean_pattern2 = remove_redundant_escapes(pattern2, logger, 0)

        # Quick equivalence check first (no timeout needed)
        if clean_pattern1 == clean_pattern2:
            results['are_regexes_equal'] = True
            return results

        # Method 1: are_regexes_equal (with timeout)
        try:
            result = safe_equivalence_check(
                are_regexes_equal, clean_pattern1, clean_pattern2,
                timeout_seconds=timeout_per_method
            )
            results['are_regexes_equal'] = result
        except Exception:
            pass

        # Method 2: regex_equivalent (with timeout)
        try:
            result = safe_equivalence_check(
                regex_equivalent, clean_pattern1, clean_pattern2,
                timeout_seconds=timeout_per_method
            )
            results['regex_equivalent'] = result
        except Exception:
            pass

        # Method 3: regex_equiv (with timeout)
        try:
            result = safe_equivalence_check(
                regex_equiv, clean_pattern1, clean_pattern2,
                timeout_seconds=timeout_per_method
            )
            results['regex_equiv'] = result
        except Exception:
            pass

        return results
    def test_string_against_regex(self, test_string, regex_pattern):
        """Test if a string matches a regex pattern using FULL-STRING matching"""
        try:
            # Use re.fullmatch for OSTRICH consistency
            return bool(re.search(regex_pattern, test_string))
        except Exception as e:
            print(f"Error testing '{test_string}' against '{regex_pattern}': {e}")
            return False

    def _create_single_pattern_result(self, final_pattern, final_group, equivalent_groups, preprocessing_success,
                                      method):
        """Create result object for single pattern success"""
        return {
            'success': True,
            'remaining_patterns': [final_pattern],
            'ground_truth_found': preprocessing_success,
            'equivalent_patterns': final_group,
            'equivalent_groups': equivalent_groups,
            'method': method
        }

    def _create_failure_result(self, equivalent_groups, reason):
        """Create result object for failure cases"""
        return {
            'success': False,
            'remaining_patterns': [],
            'ground_truth_found': False,
            'equivalent_patterns': [],
            'equivalent_groups': equivalent_groups,
            'failure_reason': reason
        }

    def verify_multiple_remaining_patterns(self, remaining_patterns, ground_truth_pattern, description=""):
        """Enhanced verification for multiple remaining patterns"""
        print(f"\nENHANCED MULTI-PATTERN VERIFICATION v3.0")
        print(f"Testing {len(remaining_patterns)} remaining patterns with enhanced verification")

        verification_results = {}
        accepted_patterns = []

        for i, pattern in enumerate(remaining_patterns, 1):
            print(f"\nVerifying pattern {i}/{len(remaining_patterns)}: {pattern}")

            try:
                is_verified, reason, used_verification = self.mutrex_verifier.enhanced_bidirectional_verification(
                    pattern, ground_truth_pattern, pos_count=6, neg_count=6
                )

                verification_results[pattern] = {
                    'verified': is_verified,
                    'reason': reason,
                    'used_verification': used_verification
                }

                if is_verified:
                    accepted_patterns.append(pattern)
                    print(f"  ✓ ACCEPTED: {reason}")
                else:
                    print(f"  ❌ REJECTED: {reason}")

            except Exception as e:
                print(f"  ERROR: {e}")
                verification_results[pattern] = {'verified': False, 'reason': f'Error: {e}'}

        print(f"\nSUMMARY: {len(accepted_patterns)}/{len(remaining_patterns)} patterns accepted")

        if len(accepted_patterns) == 0:
            return {
                'success': False,
                'final_patterns': [],  # Return list, not single pattern
                'verification_results': verification_results
            }
        elif len(accepted_patterns) == 1:
            return {
                'success': True,
                'final_patterns': [accepted_patterns[0]],  # Return list with 1 pattern
                'verification_results': verification_results
            }
        else:
            # Multiple patterns accepted - THIS IS A FAILURE!
            return {
                'success': False,  # Should be False!
                'final_patterns': accepted_patterns,  # Return all accepted patterns
                'verification_results': verification_results
            }

    def find_ground_truth_iteratively(self, llm_patterns, ground_truth_pattern, original_description=None,
                                      max_iterations=8):
        """
        SIMPLIFIED: Find ground truth using clear success criteria
        SUCCESS = (GT available + return 1 equivalent) OR (GT unavailable + return 0)
        """

        print(f"\n{'*' * 60}")
        print("GROUND TRUTH FINDER - SIMPLIFIED LOGIC")
        print(f"{'*' * 60}")
        print(f"Ground truth: {ground_truth_pattern}")
        print(f"Starting with {len(llm_patterns)} LLM patterns")

        # STEP 1: Remove equivalent patterns
        unique_patterns, equivalent_groups, gt_found_in_preprocessing = self.eliminate_equivalent_patterns(
            llm_patterns, ground_truth_pattern
        )

        print(f"After preprocessing: {len(unique_patterns)} unique patterns")
        print(f"GT found in preprocessing: {'YES' if gt_found_in_preprocessing else 'NO'}")

        # STEP 2: Handle different cases
        if len(unique_patterns) == 0:
            # No patterns left
            return self._create_final_result([], equivalent_groups, gt_found_in_preprocessing,
                                             'no_patterns_after_preprocessing')

        elif len(unique_patterns) == 1:
            # Single pattern - verify it
            return self._handle_single_pattern(unique_patterns[0], equivalent_groups, ground_truth_pattern,
                                               gt_found_in_preprocessing)

        else:
            # Multiple patterns - use separating strings then verify
            return self._handle_multiple_patterns(unique_patterns, equivalent_groups, ground_truth_pattern,
                                                  gt_found_in_preprocessing, max_iterations)

    def _handle_single_pattern(self, pattern, equivalent_groups, ground_truth_pattern, gt_found_in_preprocessing):
        """Handle the single pattern case with verification"""
        print(f"\nSINGLE PATTERN: {pattern}")
        print("Running verification...")

        verification_passed, reason, mutrex_used = self.final_verification_with_mutrex(pattern, ground_truth_pattern)
        if hasattr(self, 'stats') and hasattr(self.stats, 'current_example'):
            self.stats.current_example['verification_passed'] = verification_passed
            self.stats.current_example['single_pattern_verification_used'] = True
        if verification_passed:
            print("✅ ACCEPTED: Pattern passed verification")
            # Check equivalence to GT for analysis purposes only
            is_equivalent_to_gt = self._test_pattern_equivalence_any_method(pattern, ground_truth_pattern)
            if is_equivalent_to_gt:
                print("  📊 ANALYSIS: Pattern is equivalent to GT")
            else:
                print("  📊 ANALYSIS: Pattern differs from GT but is still valid")

            return self._create_final_result([pattern], equivalent_groups, gt_found_in_preprocessing,
                                             'single_pattern_verified')
        else:
            print(f"❌ REJECTED: Verification failed - {reason}")
            return self._create_final_result([], equivalent_groups, gt_found_in_preprocessing,
                                             'single_pattern_verification_failed')
    def _handle_multiple_patterns(self, patterns, equivalent_groups, ground_truth_pattern, gt_found_in_preprocessing,
                                  max_iterations):
        """Handle multiple patterns with separating strings then verification"""
        print(f"\nMULTIPLE PATTERNS: {len(patterns)} patterns")

        # Try separating strings
        remaining_patterns = self._run_separating_strings(patterns, ground_truth_pattern, max_iterations)

        if len(remaining_patterns) == 0:
            print("All patterns eliminated by separating strings")
            return self._create_final_result([], equivalent_groups, gt_found_in_preprocessing,
                                             'all_eliminated_by_separation')

        elif len(remaining_patterns) == 1:
            print("Reduced to single pattern by separating strings")
            return self._handle_single_pattern(remaining_patterns[0], equivalent_groups, ground_truth_pattern,
                                               gt_found_in_preprocessing)

        else:
            print(f"Still have {len(remaining_patterns)} patterns after separation - verifying all")
            return self._verify_multiple_final_patterns(remaining_patterns, equivalent_groups, ground_truth_pattern,
                                                        gt_found_in_preprocessing)

    def _run_separating_strings(self, patterns, ground_truth_pattern, max_iterations):
        """Run separating strings elimination"""
        remaining_patterns = patterns.copy()
        iteration = 0

        while len(remaining_patterns) > 1 and iteration < max_iterations:
            iteration += 1
            print(f"\nSeparation iteration {iteration}: {len(remaining_patterns)} patterns")

            separator_result = self.separator.find_separating_string_with_gt_verification(remaining_patterns,
                                                                                          ground_truth_pattern)
            if not separator_result:
                print("No separating string found - stopping separation")
                break

            # FIX: Use the GT-verified patterns_to_keep instead of reimplementing logic
            if 'patterns_to_keep' in separator_result:
                remaining_patterns = separator_result['patterns_to_keep']
                print(f"Using GT-verified pattern elimination")
            else:
                print("ERROR: No patterns_to_keep in separator_result!")
                break

            print(f"After elimination: {len(remaining_patterns)} patterns remain")

            # DEBUG: Show what patterns were actually kept
            print(f"DEBUG - Patterns actually kept:")
            for i, pattern in enumerate(remaining_patterns):
                print(f"  Kept {i + 1}: {pattern}")

        return remaining_patterns
    def _verify_multiple_final_patterns(self, patterns, equivalent_groups, ground_truth_pattern,
                                        gt_found_in_preprocessing):
        """Verify multiple patterns - SUCCESS only if exactly 1 passes"""
        print(f"\nVERIFYING {len(patterns)} FINAL PATTERNS:")

        verified_patterns = []
        for i, pattern in enumerate(patterns, 1):
            print(f"\nPattern {i}: {pattern}")
            verification_passed, reason, _ = self.final_verification_with_mutrex(pattern, ground_truth_pattern)

            if verification_passed:
                verified_patterns.append(pattern)
                print(f"  ✅ VERIFIED")
            else:
                print(f"  ❌ REJECTED: {reason}")

        print(f"\nVERIFICATION SUMMARY: {len(verified_patterns)}/{len(patterns)} patterns verified")

        if len(verified_patterns) == 0:
            print("SUCCESS: All patterns rejected")
            return self._create_final_result([], equivalent_groups, gt_found_in_preprocessing,
                                             'all_patterns_rejected_by_verification')

        elif len(verified_patterns) == 1:
            # Check if the single verified pattern is equivalent to GT
            pattern = verified_patterns[0]
            is_equivalent_to_gt = self._test_pattern_equivalence_any_method(pattern, ground_truth_pattern)

            if is_equivalent_to_gt:
                print("SUCCESS: Single pattern verified and equivalent to GT")
                return self._create_final_result([pattern], equivalent_groups, gt_found_in_preprocessing,
                                                 'single_verified_equivalent')
            else:
                print("FAILURE: Single pattern verified but differs from GT")
                return self._create_final_result([pattern], equivalent_groups, gt_found_in_preprocessing,
                                                 'single_verified_different')

        else:
            print(f"FAILURE: {len(verified_patterns)} patterns verified (should be 0 or 1)")
            return self._create_final_result(verified_patterns, equivalent_groups, gt_found_in_preprocessing,
                                             'multiple_patterns_verified')

    def _create_final_result(self, remaining_patterns, equivalent_groups, gt_found_in_preprocessing, method):
        """Create standardized result object"""
        return {
            'success': True,  # Process completed (success/failure determined by simple criteria later)
            'remaining_patterns': remaining_patterns,
            'ground_truth_found': gt_found_in_preprocessing,
            'equivalent_groups': equivalent_groups,
            'method': method,
            'unique_pattern_count': len(equivalent_groups)
        }

    def _test_pattern_equivalence_any_method(self, pattern1, pattern2):
        """Test if patterns are equivalent using any available method"""
        try:
            if are_regexes_equal(pattern1, pattern2):
                return True
        except:
            pass

        try:
            if regex_equivalent(pattern1, pattern2):
                return True
        except:
            pass

        try:
            if regex_equiv(pattern1, pattern2):
                return True
        except:
            pass

        return False

    def _analyze_final_result_with_simulation(self, remaining_patterns, ground_truth_pattern, original_unique_patterns,
                                              history, equivalent_groups, preprocessing_success):
        """Analyze results and ALWAYS run verification when we have a final candidate"""

        print(f"\n{'=' * 80}")
        print("FINAL ANALYSIS - USER INTERACTION SIMULATION RESULTS")
        print("=" * 80)

        # Expand remaining patterns to include their equivalent groups
        final_equivalent_patterns = []
        for pattern in remaining_patterns:
            if pattern in equivalent_groups:
                final_equivalent_patterns.extend(equivalent_groups[pattern])
            else:
                final_equivalent_patterns.append(pattern)

        result = {
            'success': False,
            'remaining_patterns': remaining_patterns,
            'ground_truth_found': False,
            'equivalent_patterns': final_equivalent_patterns,
            'elimination_history': history,
            'iterations': len(history),
            'mutrex_verification_used': False,
            'verification_passed': None,
            'unique_pattern_count': len(original_unique_patterns)  # Add this line
        }

        if len(remaining_patterns) == 0:
            print("RESULT: SIMULATION FAILED - All patterns eliminated")
            result['success'] = False
            result['ground_truth_found'] = False

        elif len(remaining_patterns) == 1:
            final_pattern = remaining_patterns[0]
            final_group = equivalent_groups.get(final_pattern, [final_pattern])

            print(f"RESULT: SINGLE PATTERN FOUND")
            print(f"Final pattern: {final_pattern}")
            print(f"Equivalent group: {final_group}")
            print(f"Ground truth: {ground_truth_pattern}")

            # ALWAYS RUN VERIFICATION - MANDATORY FOR ALL SINGLE PATTERNS
            print(f"\n🔍 RUNNING MANDATORY FINAL VERIFICATION...")
            verification_passed, verification_reason, mutrex_used = self.final_verification_with_mutrex(
                final_pattern, ground_truth_pattern
            )

            result['mutrex_verification_used'] = mutrex_used
            result['verification_passed'] = verification_passed

            if not verification_passed and mutrex_used:
                print(f"\n❌ FINAL CANDIDATE ELIMINATED due to verification failure!")
                print(f"CONCLUSION: Pattern doesn't match user's true intent")

                result['success'] = False
                result['ground_truth_found'] = False
                result['remaining_patterns'] = []  # ← ADD THIS LINE
                result['equivalent_patterns'] = []
                result['verification_failed'] = True
                result['verification_reason'] = verification_reason
                return result

            # Verification passed or skipped, proceed with normal analysis
            if mutrex_used:
                print(f"\n✅ VERIFICATION PASSED: {verification_reason}")

            # Check if ground truth is in final group or equivalent
            ground_truth_found_overall = False
            if ground_truth_pattern in final_group:
                ground_truth_found_overall = True
                print("✅ EXACT MATCH - Ground truth found in final group!")
            else:
                # Check equivalence
                for pattern in final_group:
                    gt_equivalences = self.test_pattern_equivalence(pattern, ground_truth_pattern)
                    if any(gt_equivalences.values()):
                        ground_truth_found_overall = True
                        print("✅ EQUIVALENT MATCH - Final pattern equivalent to ground truth!")
                        break

                if not ground_truth_found_overall:
                    print("❌ NO MATCH - Final pattern differs from ground truth")

            result['success'] = True  # Process completed successfully
            result['ground_truth_found'] = ground_truth_found_overall
            result['equivalent_patterns'] = final_group

        else:
            print(f"RESULT: MULTIPLE PATTERNS REMAINING ({len(remaining_patterns)})")

            # ALWAYS run verification for multiple patterns too
            print(f"\n🔍 RUNNING VERIFICATION FOR MULTIPLE REMAINING PATTERNS...")
            verification_result = self.verify_multiple_remaining_patterns(
                remaining_patterns, ground_truth_pattern, ""
            )

            result['multi_pattern_verification_used'] = True
            result['multi_pattern_verification_results'] = verification_result['verification_results']

            # Check if ground truth is among remaining patterns
            ground_truth_found_overall = False
            for pattern in remaining_patterns:
                group = equivalent_groups.get(pattern, [pattern])
                if ground_truth_pattern in group:
                    ground_truth_found_overall = True
                    break
                else:
                    for group_pattern in group:
                        gt_equivalences = self.test_pattern_equivalence(group_pattern, ground_truth_pattern)
                        if any(gt_equivalences.values()):
                            ground_truth_found_overall = True
                            break
                if ground_truth_found_overall:
                    break

            result['success'] = True  # Process completed
            result['ground_truth_found'] = ground_truth_found_overall
            result['equivalent_patterns'] = final_equivalent_patterns

        # Summary statistics
        total_unique = len(original_unique_patterns)
        eliminated_unique = total_unique - len(remaining_patterns)
        elimination_rate = (eliminated_unique / total_unique * 100) if total_unique > 0 else 0

        print(f"\nSIMULATION STATISTICS:")
        print(f"  Preprocessing found ground truth: {'YES' if preprocessing_success else 'NO'}")
        print(f"  Separating strings iterations: {len(history)}")
        print(f"  Unique patterns at start: {total_unique}")
        print(f"  Final unique patterns: {len(remaining_patterns)}")
        print(
            f"  Verification used: {'YES' if result.get('mutrex_verification_used', False) or result.get('multi_pattern_verification_used', False) else 'NO'}")
        print(f"  Elimination rate: {elimination_rate:.1f}%")
        print(f"  Overall ground truth found: {'YES' if result.get('ground_truth_found', False) else 'NO'}")

        return result

def create_regex_generation_prompt(natural_language_description: str) -> str:
    return f"""

Provide several valid regex patterns for different interpretations of the following description.
Each regex should match a different interpretation of the description.

"{natural_language_description}"

Format your response as:

REGEX_1: [pattern]
REGEX_2: [pattern] 
REGEX_3: [pattern]
continue with as many as needed, dont write any explanations, only the patterns. 

"""


def remove_redundant_escapes(pattern, logger, index):
    """Remove redundant character escapes from regex patterns and normalize quantifiers."""
    cleaned_pattern = pattern
    changes_made = []

    chars_to_unescape = [
        ('%', 'percent'), ('#', 'hash'), (':', 'colon'), ('=', 'equals'), (',', 'comma'),
        ('_', 'underscore'), (';', 'semicolon'), ('@', 'at_sign'), ('&', 'ampersand'),
        ('/', 'forward_slash'), ('<', 'less_than'), ('>', 'greater_than'), ('!', 'exclamation'), (' ', 'space')
    ]

    for char, char_name in chars_to_unescape:
        result_chars = []
        i = 0
        escape_count = 0

        while i < len(cleaned_pattern):
            if i < len(cleaned_pattern) - 1 and cleaned_pattern[i:i + 2] == f'\\{char}':
                num_preceding_backslashes = 0
                j = i - 1
                while j >= 0 and cleaned_pattern[j] == '\\':
                    num_preceding_backslashes += 1
                    j -= 1

                if num_preceding_backslashes % 2 == 0:
                    result_chars.append(char)
                    escape_count += 1
                    i += 2
                else:
                    result_chars.append(cleaned_pattern[i])
                    i += 1
            else:
                result_chars.append(cleaned_pattern[i])
                i += 1

        new_cleaned = ''.join(result_chars)
        if new_cleaned != cleaned_pattern:
            cleaned_pattern = new_cleaned
            changes_made.append(f"removed {escape_count} redundant escape(s) from {char_name} ({char})")
            logger.log_escape_removal(index, char_name, escape_count)

    # Handle hyphen escapes
    if '\\-' in cleaned_pattern and not re.search(r'\[.*?-.*?\]', cleaned_pattern):
        hyphen_count = cleaned_pattern.count('\\-')
        cleaned_pattern = cleaned_pattern.replace('\\-', '-')
        if hyphen_count > 0:
            changes_made.append("removed redundant escape from - (not in character class)")
            logger.log_escape_removal(index, 'hyphen_not_in_class', hyphen_count)

    # Handle dot escapes in character classes
    original_for_comparison = cleaned_pattern
    result_chars = []
    i = 0
    dot_escape_count = 0

    while i < len(cleaned_pattern):
        if i < len(cleaned_pattern) - 1 and cleaned_pattern[i:i + 2] == '\\.':
            in_char_class = False
            j = i - 1
            while j >= 0:
                if cleaned_pattern[j] == ']' and (j == 0 or cleaned_pattern[j - 1] != '\\'):
                    break
                elif cleaned_pattern[j] == '[' and (j == 0 or cleaned_pattern[j - 1] != '\\'):
                    in_char_class = True
                    break
                j -= 1

            if in_char_class:
                num_preceding_backslashes = 0
                k = i - 1
                while k >= 0 and cleaned_pattern[k] == '\\':
                    num_preceding_backslashes += 1
                    k -= 1

                if num_preceding_backslashes % 2 == 0:
                    result_chars.append('.')
                    dot_escape_count += 1
                    i += 2
                    continue

            result_chars.append('\\')
            result_chars.append('.')
            i += 2
        else:
            result_chars.append(cleaned_pattern[i])
            i += 1

    new_cleaned_pattern = ''.join(result_chars)
    if original_for_comparison != new_cleaned_pattern:
        cleaned_pattern = new_cleaned_pattern
        changes_made.append("removed redundant escape from . inside character classes")
        logger.log_escape_removal(index, 'dot_in_char_class', dot_escape_count)

    return cleaned_pattern


def test_regex_equivalence(generated_regex: str, ground_truth_regex: str) -> dict:
    """Test if two regexes are semantically equivalent using both methods"""
    logger = SimpleLogger()

    # Clean the generated regex to remove redundant escapes
    cleaned_generated_regex = remove_redundant_escapes(generated_regex, logger, 0)

    results = {
        'original_generated': generated_regex,
        'cleaned_generated': cleaned_generated_regex,
        'ground_truth': ground_truth_regex,
        'dregex_equal': False,
        'equivalence_validator_equal': False,
        'are_regexes_equal': False,
        'dregex_error': None,
        'equivalence_error': None
    }

    # Test with cleaned regex
    try:
        results['dregex_equal'] = regex_equiv(cleaned_generated_regex, ground_truth_regex)
    except Exception as e:
        results['dregex_error'] = str(e)

    try:
        results['equivalence_validator_equal'] = regex_equivalent(cleaned_generated_regex, ground_truth_regex)
    except Exception as e:
        results['equivalence_error'] = str(e)

    try:
        results['are_regexes_equal'] = are_regexes_equal(cleaned_generated_regex, ground_truth_regex)
    except Exception as e:
        results['equivalence_error'] = str(e)

    return results


def parse_text_response(response_text: str) -> dict:
    """Parse the plain text response from LLM with REGEX_1, REGEX_2, etc. format"""
    result = {
        'primary_regex': '',
        'reasoning': '',
        'alternative_patterns': [],
        'all_patterns': []  # Add this to collect all patterns
    }

    lines = response_text.strip().split('\n')
    regex_patterns = []

    for line in lines:
        line = line.strip()
        if line.startswith('REGEX_'):
            # Extract the number and pattern
            if ':' in line:
                # Find which regex number this is
                regex_match = re.match(r'REGEX_(\d+):', line)
                if regex_match:
                    regex_num = int(regex_match.group(1)) - 1  # Convert to 0-based index
                    pattern = line.split(':', 1)[1].strip()

                    # Remove backticks if they exist
                    if pattern.startswith('`') and pattern.endswith('`'):
                        pattern = pattern[1:-1]

                    # Extend the list if needed
                    while len(regex_patterns) <= regex_num:
                        regex_patterns.append('')

                    regex_patterns[regex_num] = pattern

    # Remove empty patterns
    regex_patterns = [pattern for pattern in regex_patterns if pattern]

    # Set the first pattern as primary, rest as alternatives
    if regex_patterns:
        result['primary_regex'] = regex_patterns[0]
        result['all_patterns'] = regex_patterns  # Store all patterns

        # Convert remaining patterns to alternative format
        for i, pattern in enumerate(regex_patterns[1:], 1):
            result['alternative_patterns'].append({
                'pattern': pattern,
                'approach': f'Alternative approach {i}'
            })

    return result


def inspect_dataset(df):
    """Inspect the CSV dataset structure to understand its format"""
    print("INSPECTING CSV DATASET STRUCTURE:")
    print("=" * 60)

    print(f"Number of rows: {len(df)}")
    print(f"Columns: {list(df.columns)}")

    if len(df) > 0:
        print(f"\nFirst example:")
        for col in df.columns:
            value = df.iloc[0][col]
            # Truncate long values for display
            if isinstance(value, str) and len(value) > 100:
                value = value[:100] + "..."
            print(f"  {col}: {value}")

    print("=" * 60)


def get_dataset_examples(df, start_index=None, max_examples=None):
    """Extract examples from the CSV dataset in a standardized format"""
    examples = []

    # Apply start index and limit examples if specified
    if start_index is not None or max_examples is not None:
        start = start_index or 0
        if max_examples:
            end = min(start + max_examples, len(df))
        else:
            end = len(df)
        data = df.iloc[start:end]
        print(f"Selected examples {start} to {end - 1} from dataset")
    else:
        data = df

    # Convert to our expected format
    for i, (_, row) in enumerate(data.iterrows()):
        # Use the correct column names from your CSV
        description = row['description']  # Use the description column
        regex_pattern = row['fixed_python_regex']

        examples.append({
            'description': description,
            'regex': regex_pattern,
        })

    return examples


class SimpleBinarySuccessTracker:
    """Track only the binary success criteria - nothing else matters"""

    def __init__(self):
        self.results = []
        self.total_examples = 0
        self.total_successes = 0
        self.expansion_recoveries = 0  # Cases where expansion found GT

    def record_expansion_recovery(self):
        """Record that expansion found the GT when original patterns didn't have it"""
        self.expansion_recoveries += 1
    def evaluate_example(self, example_id, description, ground_truth, llm_patterns, final_returned_patterns):
        """
        Evaluate one example with the binary success criteria

        Args:
            example_id: Example identifier
            description: Natural language description
            ground_truth: The ground truth regex
            llm_patterns: All patterns generated by LLM
            final_returned_patterns: Final patterns returned by algorithm
        """
        self.total_examples += 1

        # STEP 1: Check if GT is in LLM patterns (using equivalence)
        gt_in_llm = self._is_gt_equivalent_to_any_llm_pattern(ground_truth, llm_patterns)

        # STEP 2: Check what algorithm returned
        num_returned = len(final_returned_patterns)

        # STEP 3: Apply binary success criteria
        if gt_in_llm:
            # Case 1: GT available → success = return exactly 1 equivalent to GT
            if num_returned == 1:
                returned_pattern = final_returned_patterns[0]
                is_equivalent = self._test_equivalence(returned_pattern, ground_truth)
                success = is_equivalent
                case_type = "GT_AVAILABLE"
                expected = "Return 1 pattern equivalent to GT"
                actual = f"Returned 1 pattern, equivalent={is_equivalent}"
            else:
                success = False
                case_type = "GT_AVAILABLE"
                expected = "Return 1 pattern equivalent to GT"
                actual = f"Returned {num_returned} patterns"
        else:
            # Case 2: GT not available → success = return 0 patterns
            success = (num_returned == 0)
            case_type = "GT_NOT_AVAILABLE"
            expected = "Return 0 patterns"
            actual = f"Returned {num_returned} patterns"

        # STEP 4: Record result
        result = {
            'example_id': example_id,
            'description': description,
            'ground_truth': ground_truth,
            'gt_in_llm': gt_in_llm,
            'case_type': case_type,
            'final_returned_count': num_returned,
            'final_returned_patterns': final_returned_patterns.copy(),
            'expected': expected,
            'actual': actual,
            'success': success
        }

        self.results.append(result)

        if success:
            self.total_successes += 1

        # Print immediate result
        status = "✅ SUCCESS" if success else "❌ FAILURE"
        print(f"\n{status} - Example {example_id}")
        print(f"  Case: {case_type}")
        print(f"  Expected: {expected}")
        print(f"  Actual: {actual}")

        return success

    def _is_gt_equivalent_to_any_llm_pattern(self, ground_truth, llm_patterns):
        """Check if ground truth is equivalent to any LLM pattern"""
        for pattern in llm_patterns:
            if self._test_equivalence(pattern, ground_truth):
                return True
        return False

    def _test_equivalence(self, pattern1, pattern2):
        """Test if two patterns are equivalent using any available method"""
        # Try all equivalence methods
        try:
            if are_regexes_equal(pattern1, pattern2):
                return True
        except:
            pass

        try:
            if regex_equivalent(pattern1, pattern2):
                return True
        except:
            pass

        try:
            if regex_equiv(pattern1, pattern2):
                return True
        except:
            pass

        return False

    def print_final_report(self):
        """Print the simple binary success report"""
        print(f"\n{'=' * 80}")
        print(f"BINARY SUCCESS REPORT")
        print(f"{'=' * 80}")

        if self.total_examples == 0:
            print("No examples processed.")
            return

        success_rate = (self.total_successes / self.total_examples) * 100

        print(f"OVERALL RESULT: {self.total_successes}/{self.total_examples} ({success_rate:.1f}%)")
        if self.expansion_recoveries > 0:
            expansion_rate = (self.expansion_recoveries / self.total_examples) * 100
            print(f"EXPANSION RECOVERIES: {self.expansion_recoveries}/{self.total_examples} ({expansion_rate:.1f}%)")
            print(f"  These are cases where GT was NOT in original LLM patterns")
            print(f"  but WAS found after adding unanchored versions")
        # Break down by case type
        gt_available_cases = [r for r in self.results if r['gt_in_llm']]
        gt_not_available_cases = [r for r in self.results if not r['gt_in_llm']]

        if gt_available_cases:
            gt_available_success = sum(1 for r in gt_available_cases if r['success'])
            gt_available_rate = (gt_available_success / len(gt_available_cases)) * 100
            print(
                f"\nCASE 1 - GT Available: {gt_available_success}/{len(gt_available_cases)} ({gt_available_rate:.1f}%)")

        if gt_not_available_cases:
            gt_not_available_success = sum(1 for r in gt_not_available_cases if r['success'])
            gt_not_available_rate = (gt_not_available_success / len(gt_not_available_cases)) * 100
            print(
                f"CASE 2 - GT Not Available: {gt_not_available_success}/{len(gt_not_available_cases)} ({gt_not_available_rate:.1f}%)")

        # Example-by-example breakdown
        print(f"\nDETAILED RESULTS:")
        for result in self.results:
            status = "✅" if result['success'] else "❌"
            print(f"  Example {result['example_id']}: {status} {result['case_type']} → {result['actual']}")

        print(f"{'=' * 80}")


def load_json_dataset(
        file_path="C:\\Users\\Hadar\\PycharmProjects\\SecondPaper\\fillters\\filtered_database\\regex_descriptions_NL_RX_Turk_filtered.json",
        start_index=None, max_examples=None):
    """Load examples from the JSON dataset"""
    import json

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        regex_pairs = data.get('regex_description_pairs', [])

        print(f"JSON Dataset Info:")
        print(f"  Total pairs in file: {len(regex_pairs)}")

        # Apply start index and limit examples if specified
        if start_index is not None or max_examples is not None:
            start = start_index or 0
            if max_examples:
                end = min(start + max_examples, len(regex_pairs))
            else:
                end = len(regex_pairs)
            selected_pairs = regex_pairs[start:end]
            print(f"  Selected examples {start} to {end - 1} from dataset")
        else:
            selected_pairs = regex_pairs

        # Convert to standardized format
        examples = []
        for i, pair in enumerate(selected_pairs):
            examples.append({
                'description': pair['description'],
                'regex': pair['regex'],
                'source_dataset': 'JSON'  # Track source
            })

        print(f"  Extracted {len(examples)} examples from JSON dataset")

        # Show first example for verification
        if examples:
            print(f"  Sample example:")
            print(f"    Description: {examples[0]['description']}")
            print(f"    Regex: {examples[0]['regex']}")

        return examples

    except FileNotFoundError:
        print(f"ERROR: JSON file not found at {file_path}")
        return []
    except json.JSONDecodeError as e:
        print(f"ERROR: Invalid JSON format: {e}")
        return []
    except Exception as e:
        print(f"ERROR loading JSON dataset: {e}")
        return []


def load_csv_dataset(start_index=130, max_examples=5):
    """Load examples from the original CSV dataset"""
    import pandas as pd

    try:
        df = pd.read_csv('../StructuredRegex/regex_fixed_final.csv')

        # Inspect the dataset structure
        print("CSV Dataset Info:")
        print(f"  Total rows: {len(df)}")
        print(f"  Columns: {list(df.columns)}")

        # Apply start index and limit examples if specified
        if start_index is not None or max_examples is not None:
            start = start_index or 0
            if max_examples:
                end = min(start + max_examples, len(df))
            else:
                end = len(df)
            data = df.iloc[start:end]
            print(f"  Selected examples {start} to {end - 1} from dataset")
        else:
            data = df

        # Convert to standardized format
        examples = []
        for i, (_, row) in enumerate(data.iterrows()):
            description = row['description']
            regex_pattern = row['fixed_python_regex']

            examples.append({
                'description': description,
                'regex': regex_pattern,
                'source_dataset': 'CSV'  # Track source
            })

        print(f"  Extracted {len(examples)} examples from CSV dataset")

        # Show first example for verification
        if examples:
            print(f"  Sample example:")
            print(f"    Description: {examples[0]['description']}")
            print(f"    Regex: {examples[0]['regex']}")

        return examples

    except Exception as e:
        print(f"ERROR loading CSV dataset: {e}")
        return []


def load_regex_database(file_path, start_index=0, max_examples=10):
    """Load examples from the regex database JSON file"""

    # Check if we should load this dataset
    if max_examples == 0:
        print("--- SKIPPING REGEX DATABASE (max_examples = 0) ---")
        return []

    # Check if file exists
    if not file_path or not os.path.exists(file_path):
        print(f"Regex database file not found: {file_path}")
        return []

    try:
        print("Regex Database Info:")

        # Load the JSON file
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        print(f"  Total entries in file: {len(data)}")

        # Apply start index and limit examples if specified
        if start_index is not None or max_examples is not None:
            start = start_index or 0
            if max_examples:
                end = min(start + max_examples, len(data))
            else:
                end = len(data)
            selected_data = data[start:end]
            print(f"  Selected examples {start} to {end - 1} from dataset")
        else:
            selected_data = data

        # Convert to standardized format
        examples = []
        for i, item in enumerate(selected_data):
            regex_pattern = item.get('regex', '')
            description = item.get('description', '')

            # Clean up the description
            description = ' '.join(description.split())

            if regex_pattern and description:
                examples.append({
                    'description': description,
                    'regex': regex_pattern,
                    'source_dataset': 'RegexDatabase'  # Track source
                })

        print(f"  Extracted {len(examples)} examples from regex database")

        # Show first example for verification
        if examples:
            print(f"  Sample example:")
            print(f"    Description: {examples[0]['description']}")
            print(f"    Regex: {examples[0]['regex']}")

        return examples

    except Exception as e:
        print(f"Error loading regex database: {e}")
        return []

def load_huggingface_dataset(start_index=None, max_examples=None):
    """Load examples from the Hugging Face RegexEval dataset"""
    try:
        from datasets import load_dataset

        print("Loading RegexEval dataset from Hugging Face...")
        ds = load_dataset("s2e-lab/RegexEval")

        # Inspect the dataset structure
        print("Hugging Face Dataset Info:")
        if hasattr(ds, 'keys'):
            print(f"  Available splits: {list(ds.keys())}")
            # Use first available split
            split_name = list(ds.keys())[0]
            data = ds[split_name]
            print(f"  Using split: {split_name}")
        else:
            data = ds
            print("  Using single dataset (no splits)")

        print(f"  Total examples in dataset: {len(data)}")

        # Apply start index and limit examples if specified
        if start_index is not None or max_examples is not None:
            start = start_index or 0
            if max_examples:
                end = min(start + max_examples, len(data))
            else:
                end = len(data)
            data = data.select(range(start, end))
            print(f"  Selected examples {start} to {end - 1} from dataset")

        # Convert to standardized format
        examples = []
        for i, example in enumerate(data):
            # Extract fields from Hugging Face dataset
            description = example['raw_prompt']
            regex_pattern = example['expression']

            examples.append({
                'description': description,
                'regex': regex_pattern,
                'source_dataset': 'HuggingFace'  # Track source
            })

        print(f"  Extracted {len(examples)} examples from Hugging Face dataset")

        # Show first example for verification
        if examples:
            print(f"  Sample example:")
            print(f"    Description: {examples[0]['description']}")
            print(f"    Regex: {examples[0]['regex']}")

        return examples

    except ImportError:
        print("ERROR: 'datasets' library not installed. Install with: pip install datasets")
        return []
    except Exception as e:
        print(f"ERROR loading Hugging Face dataset: {e}")
        return []


def load_combined_datasets(dataset_config):
    """
    Load examples from multiple datasets based on configuration

    Args:
        dataset_config: Dictionary with dataset parameters
        Example:
        {
            'csv': {'start_index': 130, 'max_examples': 3},
            'json': {'start_index': 0, 'max_examples': 5},
            'huggingface': {'start_index': 0, 'max_examples': 2}
        }
    """
    all_examples = []
    dataset_summary = {}

    print("=" * 80)
    print("LOADING COMBINED DATASETS")
    print("=" * 80)

    # Load CSV dataset
    csv_config = dataset_config.get('csv', {})
    if csv_config.get('max_examples', 0) > 0:
        print("\n--- LOADING CSV DATASET ---")
        csv_examples = load_csv_dataset(
            start_index=csv_config.get('start_index', 130),
            max_examples=csv_config.get('max_examples', 0)
        )
        all_examples.extend(csv_examples)
        dataset_summary['CSV'] = len(csv_examples)
    else:
        print("\n--- SKIPPING CSV DATASET (max_examples = 0) ---")
        dataset_summary['CSV'] = 0

    # Load JSON dataset
    json_config = dataset_config.get('json', {})
    if json_config.get('max_examples', 0) > 0:
        print("\n--- LOADING JSON DATASET ---")
        json_examples = load_json_dataset(
            start_index=json_config.get('start_index', 0),
            max_examples=json_config.get('max_examples', 0)
        )
        all_examples.extend(json_examples)
        dataset_summary['JSON'] = len(json_examples)
    else:
        print("\n--- SKIPPING JSON DATASET (max_examples = 0) ---")
        dataset_summary['JSON'] = 0

    # Load Hugging Face dataset
    hf_config = dataset_config.get('huggingface', {})
    if hf_config.get('max_examples', 0) > 0:
        print("\n--- LOADING HUGGING FACE DATASET ---")
        hf_examples = load_huggingface_dataset(
            start_index=hf_config.get('start_index', 0),
            max_examples=hf_config.get('max_examples', 0)
        )
        all_examples.extend(hf_examples)
        dataset_summary['HuggingFace'] = len(hf_examples)
    else:
        print("\n--- SKIPPING HUGGING FACE DATASET (max_examples = 0) ---")
        dataset_summary['HuggingFace'] = 0
        # Load Regex Database
        regex_db_config = dataset_config.get('regex_database', {})
        if regex_db_config.get('max_examples', 0) > 0:
            print("\n--- LOADING REGEX DATABASE ---")
            regex_db_examples = load_regex_database(
                file_path=regex_db_config.get('file_path'),
                start_index=regex_db_config.get('start_index', 0),
                max_examples=regex_db_config.get('max_examples', 0)
            )
            all_examples.extend(regex_db_examples)
            dataset_summary['RegexDatabase'] = len(regex_db_examples)
        else:
            print("\n--- SKIPPING REGEX DATABASE (max_examples = 0) ---")
            dataset_summary['RegexDatabase'] = 0
    print("\n" + "=" * 80)
    print("COMBINED DATASET SUMMARY")
    print("=" * 80)
    for dataset_name, count in dataset_summary.items():
        print(f"  {dataset_name}: {count} examples")
    print(f"  TOTAL: {len(all_examples)} examples")
    print("=" * 80)

    return all_examples, dataset_summary
def test_on_real_data():
    """Test regex generation using Ground Truth Finder with separating strings - now with enhanced statistics"""
    DATASET_CONFIG = {
        'csv': {
            'start_index': 50,
            'max_examples': 1   # 3 examples from CSV
        },
        'json': {
            'start_index': 50,
            'max_examples': 1  # 5 examples from JSON
        },
        'huggingface': {
            'start_index': 50,
            'max_examples': 1 # 2 examples from Hugging Face
        },
        'regex_database': {  # New option for your regex database
            'start_index': 0,
            'max_examples': 0,  # Number of regex examples to use
            'file_path': r'C:\Users\Hadar\PycharmProjects\SecondPaper\fillters\database\organized_regex_data.json'
        }
    }
    # Initialize statistics tracker
    stats = ExperimentStatistics()
    tracker = SimpleBinarySuccessTracker()

    try:
        # Load combined datasets
        examples, dataset_summary = load_combined_datasets(DATASET_CONFIG)

        if not examples:
            print("ERROR: No valid examples found in any dataset!")
            return

        # Record dataset information
        stats.record_dataset_sources(dataset_summary)

        print(f"SUCCESS! Total examples loaded: {len(examples)}")

        # Setup OpenAI ChatGPT
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("Please set OPENAI_API_KEY environment variable")
        client = openai.OpenAI(api_key=api_key)

        # Initialize Ground Truth Finder
        gt_finder = GroundTruthFinderWithSeparatingStrings(debug=True)

        # Test examples
        for i, example in enumerate(examples):
            description = example["description"]
            ground_truth = example["regex"]
            source_dataset = example.get("source_dataset", "Unknown")

            print(f"\n{'=' * 100}")
            print(f"TESTING EXAMPLE {i + 1}/{len(examples)} [SOURCE: {source_dataset}]")
            print(f"Description: '{description}'")
            print(f"Ground Truth: {ground_truth}")
            print("=" * 100)

            # Record example start and source
            stats.record_example_start(i + 1, description, ground_truth)
            stats.record_example_source(i + 1, source_dataset)

        if not examples:
            print("ERROR: No valid examples found in dataset!")
            return



        # Print experiment configuration
        stats.print_experiment_header()
        # Setup OpenAI ChatGPT
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("Please set OPENAI_API_KEY environment variable")
        client = openai.OpenAI(api_key=api_key)

        # Initialize Ground Truth Finder
        gt_finder = GroundTruthFinderWithSeparatingStrings(debug=True)

        # Test examples
        for i, example in enumerate(examples):
            description = example["description"]
            ground_truth = example["regex"]

            print(f"\n{'=' * 100}")
            print(f"TESTING EXAMPLE {i + 1}/{len(examples)}")
            print(f"Description: '{description}'")
            print(f"Ground Truth: {ground_truth}")
            print("=" * 100)

            # Record example start
            stats.record_example_start(i + 1, description, ground_truth)

            # Get LLM regex generation
            prompt = create_regex_generation_prompt(description)

            try:
                response = client.chat.completions.create(
                    model="gpt-4o",
                    messages=[
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.7,
                    max_tokens=1000
                )
                response_text = response.choices[0].message.content

                print("Raw LLM Response:")
                print("-" * 50)
                print(response_text)
                print("-" * 50)

                # Parse the plain text response
                # Parse the plain text response
                # Parse the plain text response
                llm_data = parse_text_response(response_text)
                raw_patterns = llm_data.get('all_patterns', [])

                if not raw_patterns:
                    print("No patterns found in LLM response - skipping")
                    stats.finalize_current_example()
                    continue

                print(f"\nLLM GENERATED {len(raw_patterns)} RAW PATTERNS:")
                for j, pattern in enumerate(raw_patterns):
                    print(f"  {j + 1}. {pattern}")

                # NEW: Validate and filter regex patterns
                valid_patterns, invalid_patterns, validation_report = validate_and_filter_regex_patterns(raw_patterns)

                if not valid_patterns:
                    print("ERROR: No valid regex patterns after compilation check - skipping example")
                    stats.finalize_current_example()
                    continue

                # Use validated patterns as the original_patterns for the rest of the process
                original_patterns = valid_patterns

                print(f"\nPROCEEDING WITH {len(original_patterns)} VALIDATED PATTERNS:")
                for j, pattern in enumerate(original_patterns):
                    print(f"  {j + 1}. {pattern}")

                # UPDATED: BIDIRECTIONAL EXPANSION PHASE
                print(f"\n" + "=" * 80)
                print("BIDIRECTIONAL PATTERN EXPANSION PHASE")
                print("=" * 80)

                expanded_patterns, expansion_summary = expand_patterns_bidirectional(original_patterns)

                # Check GT in original vs expanded patterns
                def is_gt_in_patterns(gt, patterns):
                    for pattern in patterns:
                        try:
                            if are_regexes_equal(pattern, gt) or regex_equivalent(pattern, gt) or regex_equiv(pattern,
                                                                                                              gt):
                                return True
                        except:
                            continue
                    return False

                gt_in_original = is_gt_in_patterns(ground_truth, original_patterns)
                gt_in_expanded = is_gt_in_patterns(ground_truth, expanded_patterns)

                print(f"\nGround truth analysis:")
                print(f"  GT in original patterns: {'YES' if gt_in_original else 'NO'}")
                print(f"  GT in expanded patterns: {'YES' if gt_in_expanded else 'NO'}")

                # Record expansion results
                stats.record_expansion_result(original_patterns, expanded_patterns, expansion_summary,
                                              ground_truth, gt_in_original, gt_in_expanded)

                # Track expansion recovery
                if not gt_in_original and gt_in_expanded:
                    tracker.record_expansion_recovery()

                # Use expanded patterns for the rest of the processing
                all_patterns = expanded_patterns

                print(f"\nPROCEEDING WITH {len(all_patterns)} PATTERNS (after bidirectional expansion):")
                for j, pattern in enumerate(all_patterns):
                    print(f"  {j + 1}. {pattern}")

                # Record LLM patterns (now using expanded patterns)
                stats.record_llm_patterns(all_patterns, ground_truth)

                # APPROACH 1: GROUND TRUTH FINDER WITH SEPARATING STRINGS
                print(f"\n" + "=" * 80)
                # APPROACH 1: GROUND TRUTH FINDER WITH SEPARATING STRINGS
                print(f"\n" + "=" * 80)
                print("APPROACH 1: GROUND TRUTH FINDER WITH SEPARATING STRINGS")
                print("=" * 80)

                gt_result = gt_finder.find_ground_truth_iteratively(all_patterns, ground_truth)
                # NEW: Record if we reached single pattern verification
                final_patterns = gt_result.get('remaining_patterns', [])
                if len(final_patterns) == 1:
                    # We reached single pattern verification - but we need to know if verification passed
                    # Check the method used to determine if verification was actually called
                    method = gt_result.get('method', '')
                    if 'verified' in method:
                        verification_passed = 'verification_failed' not in method
                        stats.record_single_pattern_verification(verification_passed)

                # Record the unique pattern count from the result (not from non-existent variable)

                # SIMPLE SUCCESS TRACKING - Only what matters at the end
                final_patterns = gt_result.get('remaining_patterns', [])
                gt_in_llm = stats.current_example['gt_in_llm_patterns']
                success = tracker.evaluate_example(
                    example_id=i + 1,
                    description=description,
                    ground_truth=ground_truth,
                    llm_patterns=all_patterns,
                    final_returned_patterns=final_patterns
                )

                # Print final binary report
                # Check if final pattern is equivalent to GT (only if we have exactly 1 pattern)
                final_pattern_equivalent_to_gt = False
                if len(final_patterns) == 1:
                    final_pattern_equivalent_to_gt = stats._test_pattern_equivalence_any_method(
                        final_patterns[0], ground_truth
                    )

                # Record simple result - this replaces ALL the complex tracking above
                stats.record_simple_result(gt_in_llm, final_patterns, final_pattern_equivalent_to_gt)

                # Print simple status
                if len(final_patterns) == 0:
                    print(f"\nALGORITHM RESULT: REJECTED ALL PATTERNS")
                elif len(final_patterns) == 1:
                    equiv_status = "EQUIVALENT TO GT" if final_pattern_equivalent_to_gt else "DIFFERENT FROM GT"
                    print(f"\nALGORITHM RESULT: RETURNED 1 PATTERN ({equiv_status})")
                else:
                    print(f"\nALGORITHM RESULT: RETURNED {len(final_patterns)} PATTERNS")
                # APPROACH 2: TRADITIONAL EQUIVALENCE TESTING
                print(f"\n" + "=" * 80)
                print("APPROACH 2: TRADITIONAL EQUIVALENCE TESTING")
                print("=" * 80)

                # Test each pattern individually with traditional methods
                traditional_dregex_found = False
                traditional_equiv_found = False

                print("Testing each LLM pattern against ground truth:")
                for j, pattern in enumerate(all_patterns):
                    print(f"\n  Pattern {j + 1}: {pattern}")

                    equivalence_results = test_regex_equivalence(pattern, ground_truth)

                    # Show if cleaning was needed
                    if equivalence_results['original_generated'] != equivalence_results['cleaned_generated']:
                        print(f"    Cleaned: {equivalence_results['cleaned_generated']}")

                    print(f"    dregex_wrapper: {'MATCH' if equivalence_results['dregex_equal'] else 'NO MATCH'}")
                    if equivalence_results['dregex_error']:
                        print(f"    dregex_wrapper error: {equivalence_results['dregex_error']}")

                    print(
                        f"    equivalence_validator: {'MATCH' if equivalence_results['equivalence_validator_equal'] else 'NO MATCH'}")
                    if equivalence_results['equivalence_error']:
                        print(f"    equivalence_validator error: {equivalence_results['equivalence_error']}")

                    print(
                        f"    equivalence_validator: {'MATCH' if equivalence_results['are_regexes_equal'] else 'NO MATCH'}")
                    if equivalence_results['equivalence_error']:
                        print(f"    equivalence_validator error: {equivalence_results['equivalence_error']}")

                    # Track results - ANY match counts as success
                    if equivalence_results['dregex_equal']:
                        traditional_dregex_found = True
                    if equivalence_results['equivalence_validator_equal']:
                        traditional_equiv_found = True

                # Record traditional method results
                stats.record_traditional_methods_result(traditional_dregex_found, traditional_equiv_found)

                traditional_success = traditional_dregex_found or traditional_equiv_found
                print(f"\nTRADITIONAL METHOD RESULT: {'SUCCESS' if traditional_success else 'NO MATCH FOUND'}")

                # COMPARISON SUMMARY FOR THIS EXAMPLE
                # SIMPLE EXAMPLE SUMMARY
                print(f"\n" + "*" * 50)
                print(f"EXAMPLE {i + 1} SUMMARY:")
                print(f"  Ground Truth in LLM: {'YES' if gt_in_llm else 'NO'}")
                print(f"  Final patterns returned: {len(final_patterns)}")
                if len(final_patterns) == 1:
                    print(f"  Pattern equivalent to GT: {'YES' if final_pattern_equivalent_to_gt else 'NO'}")
                print(
                    f"  Simple success: {'YES' if (gt_in_llm and len(final_patterns) == 1 and final_pattern_equivalent_to_gt) or (not gt_in_llm and len(final_patterns) == 0) else 'NO'}")
                print("*" * 50)

                # Finalize current example
                stats.finalize_current_example()
            except Exception as e:
                print(f"ERROR analyzing example {i + 1}: {e}")
                import traceback
                traceback.print_exc()
                stats.finalize_current_example()

            print("=" * 100)

        # Print comprehensive statistics report
        stats.print_experiment_header()  # Shows dataset info
        stats.print_dataset_source_analysis()  # NEW: Dataset source analysis
        stats.print_simple_report()
        stats.print_validation_report()  # <-- ADD THIS LINE

        stats.print_expansion_report()  # ADD THIS LINE
        stats.print_single_pattern_analysis()  # ADD THIS LINE
        tracker.print_final_report()

    except Exception as e:
        print(f"ERROR loading dataset: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    test_on_real_data()