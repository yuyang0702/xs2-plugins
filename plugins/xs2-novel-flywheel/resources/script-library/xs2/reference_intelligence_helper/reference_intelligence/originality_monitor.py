"""Real-time originality monitoring for draft content.

Monitors similarity during writing process to prevent unconscious copying.
"""
import json
from array import array
from typing import Dict, List, Any, Tuple
from dataclasses import dataclass


@dataclass
class SimilarityWarning:
    """Similarity warning during writing."""
    severity: str               # low/medium/high/critical
    similarity_score: float     # 0-1
    reference_source: str       # Which reference work
    similar_segment: str        # The similar segment in reference
    suggestion: str             # How to rewrite
    location: str              # Where in the draft


def _window_layout(draft, reference, threshold):
    width = min(50, len(draft), len(reference))
    # Compare the same quotient as the public threshold check. Rounding the
    # product upward can reject a real boundary match (e.g. 7/50 == 0.14).
    required = next((n for n in range(1, width + 1) if n / width >= threshold), None)
    if required is None:
        return None
    blocks = width - required + 1
    return width, required, blocks, width // blocks


def _reference_matches(paragraphs, reference, threshold):
    layouts = [_window_layout(para, reference, threshold) for para in paragraphs]
    indexes = {}
    for paragraph, layout in zip(paragraphs, layouts):
        if layout is None:
            continue
        size = layout[3]
        positions = indexes.setdefault(size, {})
        for i in range(len(paragraph) - size + 1):
            seed = paragraph[i:i+size]
            if seed not in positions:
                positions[seed] = array('Q')

    # Index only substrings occurring in the draft, once for the whole chapter.
    for size, positions in indexes.items():
        for j in range(len(reference) - size + 1):
            occurrences = positions.get(reference[j:j+size])
            if occurrences is not None:
                occurrences.append(j)
    for paragraph, layout in zip(paragraphs, layouts):
        if layout is None:
            yield 0.0, ""
        else:
            yield _best_window(paragraph, reference, layout, indexes[layout[3]])


def _best_window(draft, reference, layout, positions):
    width, required, blocks, size = layout
    best = required - 1
    winner = None
    for i in range(len(draft) - width + 1):
        window = draft[i:i+width]
        visited = set()
        # A qualifying alignment has at most blocks-1 mismatches. At least
        # one of these disjoint blocks must therefore match exactly.
        for offset in range(0, blocks * size, size):
            for occurrence in positions[window[offset:offset+size]]:
                j = occurrence - offset
                if j < 0 or j + width > len(reference) or j in visited:
                    continue
                visited.add(j)
                segment = reference[j:j+width]
                score = sum(a == b for a, b in zip(window, segment))
                if score == width:
                    return 1.0, window
                if score > best or (score == best and winner is not None and (i, j) < winner):
                    best, winner = score, (i, j)
    if winner is None:
        return 0.0, ""
    start = winner[1]
    return best / width, reference[start:start+width]


class OriginalityMonitor:
    """Real-time originality monitoring."""
    
    def __init__(self, load_fn=None):
        """Initialize monitor.
        
        Args:
            load_fn: Function to load JSON files
        """
        self.load = load_fn
        self.reference_texts = []
        self._load_references()
    
    def _load_references(self):
        """Load reference texts for comparison."""
        if not self.load:
            return
        
        try:
            # Load reference windows
            candidates = self.load("learning/candidates.json")
            
            for candidate in candidates.get("candidates", []):
                evidence = candidate.get("evidence", {})
                raw_text = evidence.get("raw_text", "")
                if raw_text:
                    self.reference_texts.append({
                        "source": candidates.get("source", {}).get("title", "参考作品"),
                        "text": raw_text,
                        "candidate_id": candidate.get("candidate_id", "")
                    })
            
        except (OSError, ValueError, KeyError):
            pass
    
    def check_draft_segment(
        self,
        draft_text: str,
        threshold: float = 0.75
    ) -> List[SimilarityWarning]:
        """Check a draft segment for similarity.
        
        Args:
            draft_text: Draft text to check
            threshold: Similarity threshold (0-1)
            
        Returns:
            List of warnings
        """
        return self._check_segments([draft_text], threshold)[0]

    def _check_segments(self, paragraphs, threshold):
        warnings = [[] for _ in paragraphs]
        for ref in self.reference_texts:
            matches = _reference_matches(paragraphs, ref["text"], threshold)
            for paragraph, (score, segment), results in zip(paragraphs, matches, warnings):
                if score >= threshold:
                    severity = self._determine_severity(score)
                    results.append(SimilarityWarning(
                        severity=severity,
                        similarity_score=score,
                        reference_source=ref["source"],
                        similar_segment=segment[:100] + "...",
                        suggestion=self._generate_rewrite_suggestion(paragraph, segment, severity),
                        location="当前段落"
                    ))
        return warnings

    def check_full_chapter(
        self,
        chapter_text: str,
        threshold: float = 0.75
    ) -> Dict[str, Any]:
        """Check full chapter for similarity.
        
        Args:
            chapter_text: Full chapter text
            threshold: Similarity threshold
            
        Returns:
            Detailed similarity report
        """
        # Split into paragraphs
        paragraphs = [p.strip() for p in chapter_text.split("\n\n") if p.strip()]
        
        all_warnings = []
        paragraph_scores = []
        
        matches = self._check_segments(paragraphs, threshold)
        for i, (para, warnings) in enumerate(zip(paragraphs, matches)):
            
            max_score = max([w.similarity_score for w in warnings], default=0.0)
            paragraph_scores.append({
                "paragraph_index": i,
                "paragraph_preview": para[:50] + "...",
                "max_similarity": max_score,
                "warnings": len(warnings)
            })
            
            all_warnings.extend(warnings)
        
        # Overall assessment
        overall_score = sum(p["max_similarity"] for p in paragraph_scores) / len(paragraph_scores) if paragraph_scores else 0.0
        
        return {
            "overall_similarity": overall_score,
            "total_warnings": len(all_warnings),
            "critical_warnings": sum(1 for w in all_warnings if w.severity == "critical"),
            "high_warnings": sum(1 for w in all_warnings if w.severity == "high"),
            "paragraph_scores": paragraph_scores,
            "warnings": [
                {
                    "severity": w.severity,
                    "similarity_score": w.similarity_score,
                    "reference_source": w.reference_source,
                    "similar_segment": w.similar_segment,
                    "suggestion": w.suggestion,
                    "location": w.location
                }
                for w in all_warnings
            ],
            "recommendation": self._generate_overall_recommendation(overall_score, all_warnings)
        }
    
    def _calculate_similarity(
        self,
        text1: str,
        text2: str
    ) -> Tuple[float, str]:
        """Calculate similarity between two texts.
        
        Args:
            text1: First text
            text2: Second text
            
        Returns:
            Tuple of (similarity_score, most_similar_segment)
        """
        return next(_reference_matches([text1], text2, 0))

    def _determine_severity(self, similarity: float) -> str:
        """Determine warning severity.
        
        Args:
            similarity: Similarity score
            
        Returns:
            Severity level
        """
        if similarity >= 0.95:
            return "critical"
        elif similarity >= 0.85:
            return "high"
        elif similarity >= 0.75:
            return "medium"
        else:
            return "low"
    
    def _generate_rewrite_suggestion(
        self,
        draft_text: str,
        similar_part: str,
        severity: str
    ) -> str:
        """Generate rewrite suggestion.
        
        Args:
            draft_text: Draft text
            similar_part: Similar segment from reference
            severity: Warning severity
            
        Returns:
            Rewrite suggestion
        """
        suggestions = {
            "critical": "⚠️ 极高相似度！必须完全重写此段落，改变：\n1. 句式结构\n2. 用词选择\n3. 表达角度\n4. 细节描写",
            "high": "⚠️ 高相似度。建议：\n1. 改变叙述视角\n2. 调整句子顺序\n3. 用不同的修辞手法\n4. 增加原创细节",
            "medium": "⚠️ 中等相似度。建议：\n1. 保留核心思路\n2. 改写具体表达\n3. 融入你的角色特点\n4. 添加个人风格",
            "low": "提示：有一定相似度，可以微调表达方式。"
        }
        
        return suggestions.get(severity, "建议审查并调整")
    
    def _generate_overall_recommendation(
        self,
        overall_score: float,
        warnings: List[SimilarityWarning]
    ) -> str:
        """Generate overall recommendation.
        
        Args:
            overall_score: Overall similarity score
            warnings: All warnings
            
        Returns:
            Recommendation text
        """
        if overall_score >= 0.9:
            return "🚫 整章相似度过高，强烈建议大幅改写"
        elif overall_score >= 0.8:
            return "⚠️ 章节相似度较高，建议重点修改标记段落"
        elif overall_score >= 0.7:
            return "⚠️ 章节有明显相似之处，建议调整部分段落"
        elif overall_score >= 0.5:
            return "✅ 章节整体原创性良好，个别地方可微调"
        else:
            return "✅ 章节原创性优秀，保持当前风格"
    
    def save_monitoring_report(
        self,
        report: Dict,
        output_path: str = "learning/originality_monitoring.json"
    ) -> None:
        """Save monitoring report.
        
        Args:
            report: Monitoring report
            output_path: Output file path
        """
        data = {
            "schema": "xs2.originality.monitoring.v1",
            "report": report,
            "timestamp": str(__import__("datetime").datetime.now())
        }
        
        from pathlib import Path
        Path(output_path).write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
    
    def generate_markdown_report(
        self,
        report: Dict,
        chapter_num: int = None
    ) -> str:
        """Generate human-readable markdown report.
        
        Args:
            report: Monitoring report
            chapter_num: Chapter number
            
        Returns:
            Markdown formatted report
        """
        md = f"# 原创性检测报告\n\n"
        
        if chapter_num:
            md += f"**章节**：第 {chapter_num} 章\n"
        
        md += f"**整体相似度**：{report['overall_similarity']*100:.1f}%\n"
        md += f"**总警告数**：{report['total_warnings']}\n"
        md += f"  - 严重：{report['critical_warnings']}\n"
        md += f"  - 高风险：{report['high_warnings']}\n\n"
        
        md += f"## 总体评估\n\n{report['recommendation']}\n\n"
        
        # Critical and high warnings
        high_priority = [w for w in report['warnings'] if w['severity'] in ['critical', 'high']]
        
        if high_priority:
            md += f"## 需要立即处理的问题\n\n"
            for i, w in enumerate(high_priority, 1):
                md += f"### {i}. {w['severity'].upper()} - 相似度 {w['similarity_score']*100:.1f}%\n\n"
                md += f"**参考来源**：{w['reference_source']}\n\n"
                md += f"**相似片段**：\n```\n{w['similar_segment']}\n```\n\n"
                md += f"**建议**：\n{w['suggestion']}\n\n"
                md += "---\n\n"
        
        # Paragraph breakdown
        md += "## 段落详情\n\n"
        for para in report['paragraph_scores']:
            status = "🔴" if para['max_similarity'] >= 0.8 else ("🟡" if para['max_similarity'] >= 0.6 else "🟢")
            md += f"- {status} 段落 {para['paragraph_index']+1}：相似度 {para['max_similarity']*100:.1f}%\n"
            md += f"  > {para['paragraph_preview']}\n"
        
        return md
