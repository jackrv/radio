import Foundation

@main struct Main {
    static func main() {
        let initial = PTTCalibration()
        let first = initial.adding(40)
        let second = first.adding(30)
        let third = second.adding(35)
        precondition([initial, first, second, third].map(\.delay) == [1000, 220, 140, 95])
        precondition(PTTCalibration(stored: third.stored).count == 3)
        precondition(third.adding(80).stored == third.stored)
        precondition(first.adding(500).stored == first.stored)

        let click = PTTClickDetector()
        for ms in stride(from: -25, through: 0, by: 5) { click.observe(level: 0.001, ending: Double(ms)) }
        for ms in stride(from: 5, through: 25, by: 5) { click.observe(level: 0.03, ending: Double(ms)) }
        for ms in stride(from: 30, through: 65, by: 5) { click.observe(level: 0.001, ending: Double(ms)) }
        precondition(click.estimate == nil)
        click.observe(level: 0.001, ending: 70)
        precondition(click.estimate == 25)

        let late = PTTClickDetector()
        for ms in stride(from: 5, through: 125, by: 5) { late.observe(level: 0.001, ending: Double(ms)) }
        late.observe(level: 0.03, ending: 130)
        precondition(late.finished && late.estimate == nil)

        let sustained = PTTClickDetector()
        for ms in stride(from: 5, through: 355, by: 5) { sustained.observe(level: 0.03, ending: Double(ms)) }
        precondition(sustained.finished && sustained.estimate == nil)

        var smoother = LevelSmoother()
        precondition(smoother.add(0, now: 0) == 0)
        precondition(smoother.add(1, now: 0.032) == nil && smoother.add(0, now: 0.064) == nil)
        precondition(smoother.add(0, now: 0.096)! > 0.8)
        let down = smoother.add(0, now: 0.192)!
        precondition(down > 0.4 && down < 0.6)

        // Битий кадр (NaN) не застряє в рівні: інакше розмір кілець PTT стає NaN.
        var broken = LevelSmoother()
        _ = broken.add(.nan, now: 0)
        precondition(broken.add(.nan, now: 0.1) == 0 && broken.add(.infinity, now: 0.2) == 0)
    }
}
